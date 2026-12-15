from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import secrets
import time
from typing import Any

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection, models
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from accounts.models import AuthToken, Profile
from accounts.serializers import _plan_active
from .insights import record_quote
from .models import PaymentLink, SavedQuote, SharedQuote
from .pricing import CURRENCY, QuoteValidationError, calculate_quote

logger = logging.getLogger(__name__)
User = get_user_model()


def _bearer_user(request: HttpRequest):
  auth_header = request.headers.get("Authorization", "")
  if not auth_header.startswith("Bearer "):
    return None
  token_key = auth_header[7:].strip()
  if not token_key:
    return None
  try:
    token = AuthToken.objects.select_related("user").get(key=token_key)
  except AuthToken.DoesNotExist:
    return None
  return token.user


def _json_payload(request: HttpRequest) -> tuple[Any, JsonResponse | None]:
  try:
    payload = json.loads(request.body.decode("utf-8"))
  except (json.JSONDecodeError, UnicodeDecodeError):
    return None, JsonResponse({"error": "El JSON no es válido."}, status=400)
  return payload, None


def _mp_headers(token: str) -> dict[str, str]:
  return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _platform_fee(amount_mxn: int, *, is_premium: bool) -> int:
  if is_premium:
    return 0
  percent = float(getattr(settings, "PLATFORM_FEE_PERCENT", 2) or 0)
  return int(round(amount_mxn * (percent / 100.0)))


@require_GET
def index(request: HttpRequest) -> JsonResponse:
  return JsonResponse(
    {
      "service": "Tarifapp API",
      "status": "ok",
      "currency": CURRENCY,
      "endpoints": {
        "health": "/api/health",
        "quote": "POST /api/quote",
        "legal": "POST /api/quotes/legal",
      },
    }
  )


@require_GET
def health(request: HttpRequest) -> JsonResponse:
  from .legal import legal_review_is_configured

  return JsonResponse(
    {
      "status": "ok",
      "service": "tarifa-api",
      "currency": CURRENCY,
      "database": connection.vendor,
      "features": {
        "payments": bool(getattr(settings, "MP_ACCESS_TOKEN", "")),
        "email": bool(getattr(settings, "EMAIL_DELIVERY_CONFIGURED", False)),
        "legalReview": bool(getattr(settings, "LEGAL_REVIEW_ENABLED", True)),
        "legalSearch": legal_review_is_configured(),
      },
    }
  )


@csrf_exempt
@require_POST
def quote(request: HttpRequest) -> JsonResponse:
  if request.content_type != "application/json":
    return JsonResponse({"error": "Envía el cuerpo como application/json."}, status=415)

  payload, error = _json_payload(request)
  if error:
    return error

  try:
    result = calculate_quote(payload)
  except QuoteValidationError as exc:
    return JsonResponse({"error": "Revisa los campos marcados.", "fields": exc.fields}, status=400)

  if (
    isinstance(payload, dict)
    and payload.get("record") is True
    and getattr(settings, "QUOTE_ANALYTICS_ENABLED", True)
  ):
    try:
      record_quote(payload, result)
    except Exception:  # pragma: no cover
      logger.exception("No se pudo registrar la cotización anónima.")

  return JsonResponse(result)




def _agent_client_key(request: HttpRequest) -> str:
  forwarded = request.headers.get("X-Forwarded-For", "")
  ip = forwarded.split(",")[0].strip() if forwarded else ""
  if not ip:
    ip = request.META.get("REMOTE_ADDR", "unknown")
  return hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]


def _legal_rate_limited(request: HttpRequest) -> bool:
  per_minute = int(getattr(settings, "LEGAL_RATE_LIMIT_PER_MINUTE", 6) or 0)
  per_day = int(getattr(settings, "LEGAL_RATE_LIMIT_PER_DAY", 40) or 0)
  if per_minute <= 0 and per_day <= 0:
    return False
  client_key = _agent_client_key(request)
  limited = False
  if per_minute > 0:
    key = f"legal-rate:min:{client_key}:{int(time.time() // 60)}"
    count = cache.get(key, 0) + 1
    cache.set(key, count, timeout=120)
    limited = limited or count > per_minute
  if per_day > 0:
    key = f"legal-rate:day:{client_key}:{timezone.now().strftime('%Y%m%d')}"
    count = cache.get(key, 0) + 1
    cache.set(key, count, timeout=60 * 60 * 24)
    limited = limited or count > per_day
  return limited


@csrf_exempt
@require_POST
def legal_review(request: HttpRequest) -> JsonResponse:
  """Revisión legal orientativa a partir del brief, sin datos personales."""
  if request.content_type != "application/json":
    return JsonResponse({"error": "Envía el cuerpo como application/json."}, status=415)

  payload, error = _json_payload(request)
  if error:
    return error

  try:
    from .legal import (
      LEGAL_DISCLAIMER,
      LegalReviewUnavailable,
      build_legal_review_cached,
      sanitize_legal_context,
    )
  except ImportError:
    logger.exception("El módulo de revisión legal no está disponible.")
    return JsonResponse(
      {
        "available": False,
        "error": "La revisión legal no está disponible en este servidor.",
        "disclaimer": "",
      },
      status=503,
    )

  context = sanitize_legal_context(payload)
  if not context:
    return JsonResponse(
      {"error": "Envía los datos del brief para revisar el contexto legal."},
      status=400,
    )

  if _legal_rate_limited(request):
    response = JsonResponse(
      {
        "available": False,
        "error": "Has alcanzado el límite de revisiones por ahora. "
        "Intenta de nuevo en un rato.",
      },
      status=429,
    )
    response["Retry-After"] = "60"
    return response

  try:
    review = build_legal_review_cached(context)
  except LegalReviewUnavailable as exc:
    logger.info("Revisión legal no disponible: %s", exc)
    return JsonResponse(
      {
        "available": False,
        "error": "No encontramos fuentes legales disponibles en este momento.",
        "disclaimer": LEGAL_DISCLAIMER,
      },
      status=503,
    )
  except Exception:
    logger.exception("No se pudo generar la revisión legal.")
    return JsonResponse(
      {
        "available": False,
        "error": "No pudimos revisar el contexto legal ahora.",
        "disclaimer": LEGAL_DISCLAIMER,
      },
      status=502,
    )

  if not review.get("available"):
    return JsonResponse(
      {
        **review,
        "error": "No encontramos fuentes legales disponibles en este momento.",
      },
      status=503,
    )

  return JsonResponse(review)


@csrf_exempt
@require_POST
def create_payment_link(request: HttpRequest) -> JsonResponse:
  """Crea un link de pago (Mercado Pago) para una cotización."""
  if request.content_type != "application/json":
    return JsonResponse({"error": "Envía el cuerpo como application/json."}, status=415)

  payload, error = _json_payload(request)
  if error:
    return error
  if not isinstance(payload, dict):
    return JsonResponse({"error": "Payload inválido."}, status=400)

  amount = payload.get("amountMxn")
  try:
    amount_mxn = int(amount)
  except (TypeError, ValueError):
    return JsonResponse({"error": "amountMxn debe ser un entero."}, status=400)
  if amount_mxn < 10 or amount_mxn > 500000:
    return JsonResponse({"error": "El monto debe estar entre 10 y 500,000 MXN."}, status=400)

  concept = str(payload.get("concept") or "Pago de proyecto")[:120].strip() or "Pago de proyecto"
  quote_payload = payload.get("quote") if isinstance(payload.get("quote"), dict) else {}

  user = _bearer_user(request)
  profile = None
  if user:
    profile = getattr(user, "profile", None)
    if profile is None:
      profile = Profile.objects.create(user=user, display_name=user.first_name or user.username)

  is_premium = bool(profile and profile.mp_subscriber)
  platform_fee = _platform_fee(amount_mxn, is_premium=is_premium)
  payout_clabe = (profile.payout_clabe if profile else "") or ""

  token = secrets.token_urlsafe(18).replace("-", "").replace("_", "")[:32]
  link = PaymentLink.objects.create(
    user=user if user and user.is_authenticated else None,
    token=token,
    concept=concept,
    amount_mxn=amount_mxn,
    platform_fee_mxn=platform_fee,
    currency="MXN",
    payout_clabe=payout_clabe,
    quote_payload=quote_payload,
  )

  public_base = (getattr(settings, "PUBLIC_SITE_URL", "") or "").rstrip("/")
  back_url = f"{public_base}/pago/{token}" if public_base else ""

  mp_token = getattr(settings, "MP_ACCESS_TOKEN", "")
  if mp_token:
    pref = {
      "items": [
        {
          "title": concept,
          "quantity": 1,
          "currency_id": "MXN",
          "unit_price": amount_mxn,
        }
      ],
      "external_reference": token,
      "metadata": {
        "payment_link_token": token,
        "platform_fee_mxn": platform_fee,
        "payout_clabe": payout_clabe,
      },
    }
    if platform_fee > 0:
      # Comisión de plataforma (marketplace/application fee). Requiere cuenta/vendedor configurado para split real.
      pref["marketplace_fee"] = platform_fee
    if back_url:
      pref["back_urls"] = {"success": back_url, "pending": back_url, "failure": back_url}
      pref["auto_return"] = "approved"
    notification_url = getattr(settings, "MP_WEBHOOK_URL", "")
    if notification_url:
      pref["notification_url"] = notification_url

    # Si el usuario conectó Mercado Pago (OAuth marketplace), cobrar en su cuenta.
    seller_token = (profile.mp_access_token if profile and profile.mp_access_token else "").strip()
    headers = _mp_headers(seller_token or mp_token)
    try:
      resp = requests.post(
        "https://api.mercadopago.com/checkout/preferences",
        json=pref,
        headers=headers,
        timeout=15,
      )
      if resp.ok:
        data = resp.json()
        link.mp_preference_id = str(data.get("id") or "")
        link.init_point = str(data.get("init_point") or data.get("sandbox_init_point") or "")
        link.save(update_fields=["mp_preference_id", "init_point", "updated_at"])
      else:
        logger.warning("MP preference error: %s %s", resp.status_code, resp.text[:500])
    except Exception:
      logger.exception("No se pudo crear preferencia de Mercado Pago")

  pay_url = link.init_point or back_url or f"/pago/{token}"
  return JsonResponse({
    "ok": True,
    "token": link.token,
    "payUrl": pay_url,
    "amountMxn": link.amount_mxn,
    "platformFeeMxn": 0,
    "premiumApplied": True,
    "clabeSaved": bool(payout_clabe),
    "mpConfigured": bool(mp_token),
  }, status=201)


@require_GET
def get_payment_link(request: HttpRequest, token: str) -> JsonResponse:
  try:
    link = PaymentLink.objects.get(token=token)
  except PaymentLink.DoesNotExist:
    return JsonResponse({"error": "Link no encontrado."}, status=404)
  return JsonResponse({
    "token": link.token,
    "concept": link.concept,
    "amountMxn": link.amount_mxn,
    "platformFeeMxn": link.platform_fee_mxn,
    "currency": link.currency,
    "status": link.status,
    "payUrl": link.init_point,
    "clabeSaved": bool(link.payout_clabe),
    "createdAt": link.created_at.isoformat(),
  })


def _mp_api_get(
  path: str, params: dict[str, Any] | None = None
) -> dict[str, Any] | None:
  """Consulta la API de Mercado Pago; devuelve None si no se puede confirmar."""
  token = getattr(settings, "MP_ACCESS_TOKEN", "")
  if not token:
    return None
  try:
    resp = requests.get(
      f"https://api.mercadopago.com{path}",
      headers=_mp_headers(token),
      params=params,
      timeout=15,
    )
  except Exception:
    logger.exception("No se pudo consultar Mercado Pago: %s", path)
    return None
  if not resp.ok:
    logger.warning("Mercado Pago %s: %s %s", path, resp.status_code, resp.text[:300])
    return None
  try:
    data = resp.json()
  except ValueError:
    return None
  return data if isinstance(data, dict) else None


def _mp_datetime(value: Any):
  if not value:
    return None
  parsed = parse_datetime(str(value))
  if parsed is None:
    return None
  if timezone.is_naive(parsed):
    parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
  return parsed


def _pro_active_until(preapproval: dict[str, Any]):
  """Cubre el periodo pagado y deja 5 días de margen para el siguiente cobro."""
  next_payment = _mp_datetime(preapproval.get("next_payment_date"))
  if next_payment:
    until = next_payment + timezone.timedelta(days=5)
    if until > timezone.now():
      return until
  return timezone.now() + timezone.timedelta(days=35)


def _apply_preapproval(profile: Profile, preapproval: dict[str, Any]) -> None:
  status = str(preapproval.get("status") or "")
  if status == "authorized":
    plan = "pro"
    subscriber = True
    until = _pro_active_until(preapproval)
  elif status in {"cancelled", "paused"}:
    # Cancelar detiene las renovaciones, pero no quita los días ya pagados.
    subscriber = False
    until = profile.plan_active_until
    if until and until > timezone.now():
      plan = "pro"
    else:
      plan = "free"
      until = None
  else:
    return
  profile.plan = plan
  profile.mp_subscriber = subscriber
  profile.plan_active_until = until
  if status == "authorized":
    profile.mp_pass_token = ""
  profile.save(
    update_fields=[
      "plan",
      "mp_subscriber",
      "plan_active_until",
      "mp_pass_token",
      "updated_at",
    ]
  )


def _activate_pass(profile: Profile) -> None:
  """Activa 24 horas de Pase diario; si ya hay Pase, extiende el vencimiento."""
  if profile.plan == "pro" and _plan_active(profile):
    return
  hours = int(getattr(settings, "PLAN_PASS_DURATION_HOURS", 24) or 24)
  now = timezone.now()
  base = now
  current_until = profile.plan_active_until
  if (
    profile.plan == "pass"
    and current_until
    and current_until > now
  ):
    base = current_until
  profile.plan = "pass"
  profile.plan_active_until = base + timezone.timedelta(hours=hours)
  profile.mp_pass_token = ""
  profile.save(
    update_fields=[
      "plan",
      "plan_active_until",
      "mp_pass_token",
      "updated_at",
    ]
  )


def _profile_for_preapproval(
  preapproval_id: str, preapproval: dict[str, Any]
) -> Profile | None:
  profile = Profile.objects.filter(mp_preapproval_id=preapproval_id).first()
  if profile:
    return profile
  external_reference = str(preapproval.get("external_reference") or "")
  if not external_reference.startswith("plan:pro:user:"):
    return None
  try:
    user_id = int(external_reference.split(":")[3])
  except (IndexError, ValueError):
    return None
  profile = Profile.objects.filter(user_id=user_id).first()
  if profile and not profile.mp_preapproval_id:
    profile.mp_preapproval_id = preapproval_id
    profile.save(update_fields=["mp_preapproval_id", "updated_at"])
  return profile


def _sync_preapproval(preapproval_id: str) -> None:
  preapproval = _mp_api_get(f"/preapproval/{preapproval_id}")
  if not preapproval:
    return
  profile = _profile_for_preapproval(preapproval_id, preapproval)
  if profile:
    _apply_preapproval(profile, preapproval)


def _sync_pending_pass(profile: Profile) -> None:
  """Busca el pago del Pase si el webhook todavía no lo confirmó."""
  token = getattr(profile, "mp_pass_token", "")
  if not token:
    return
  external_reference = f"plan:pass:user:{profile.user_id}:{token}"
  data = _mp_api_get(
    "/v1/payments/search",
    params={
      "external_reference": external_reference,
      "sort": "date_created",
      "criteria": "desc",
      "limit": 5,
    },
  )
  if not data:
    return
  for payment in data.get("results") or []:
    if not isinstance(payment, dict):
      continue
    if str(payment.get("status") or "") == "approved":
      _activate_pass(profile)
      return


def _sync_authorized_payment(data_id: str) -> None:
  """Renueva Pro con cada cobro mensual aprobado de la suscripción."""
  authorized = _mp_api_get(f"/authorized_payments/{data_id}")
  if not authorized:
    return
  preapproval_id = str(authorized.get("preapproval_id") or "")
  if not preapproval_id:
    return
  payment = authorized.get("payment") or {}
  payment_status = str(payment.get("status") or "")
  if payment_status == "approved":
    _sync_preapproval(preapproval_id)
    return
  if payment_status in {"refunded", "charged_back"}:
    profile = Profile.objects.filter(mp_preapproval_id=preapproval_id).first()
    if profile:
      profile.plan = "free"
      profile.mp_subscriber = False
      profile.plan_active_until = None
      profile.save(
        update_fields=["plan", "mp_subscriber", "plan_active_until", "updated_at"]
      )


@csrf_exempt
@require_POST
def mercadopago_webhook(request: HttpRequest) -> JsonResponse:
  """Webhook de Mercado Pago. Confirma pagos y suscripciones."""
  secret = getattr(settings, "MERCADO_PAGO_WEBHOOK_SECRET", "")
  if secret:
    signature = request.headers.get("x-signature", "")
    request_id = request.headers.get("x-request-id", "")
    data_id = request.GET.get("data.id") or request.GET.get("id") or ""
    # Validación básica HMAC cuando hay secreto configurado.
    try:
      parts = dict(item.split("=", 1) for item in signature.split(",") if "=" in item)
      ts = parts.get("ts", "")
      v1 = parts.get("v1", "")
      manifest = f"id:{data_id};request-id:{request_id};ts:{ts};"
      digest = hmac.new(secret.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256).hexdigest()
      if not hmac.compare_digest(digest, v1):
        return JsonResponse({"error": "Firma inválida"}, status=401)
    except Exception:
      return JsonResponse({"error": "Firma inválida"}, status=401)

  payload, _ = _json_payload(request)
  if not isinstance(payload, dict):
    payload = {}
  topic = request.GET.get("topic") or payload.get("type") or payload.get("action") or ""
  data_id = (request.GET.get("data.id") or request.GET.get("id") or (payload.get("data") or {}).get("id") or "")

  topic_text = str(topic).lower()

  # Primero suscripciones: "subscription_authorized_payment" también contiene
  # la palabra "payment" y no debe consultarse como un pago suelto.
  if "authorized_payment" in topic_text and data_id:
    _sync_authorized_payment(str(data_id))
  elif "preapproval" in topic_text and data_id:
    _sync_preapproval(str(data_id))
  elif "payment" in topic_text and data_id:
    payment = _mp_api_get(f"/v1/payments/{data_id}")
    if payment:
      ext = str(payment.get("external_reference") or "")
      status = str(payment.get("status") or "")
      if ext.startswith("plan:pass:user:"):
        if status == "approved":
          try:
            user_id = int(ext.split(":")[3])
          except (IndexError, ValueError):
            user_id = 0
          profile = Profile.objects.filter(user_id=user_id).first() if user_id else None
          if profile:
            _activate_pass(profile)
      elif ext:
        PaymentLink.objects.filter(token=ext).update(
          status="paid" if status == "approved" else "pending",
          mp_payment_id=str(payment.get("id") or data_id),
          updated_at=timezone.now(),
        )

  return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def create_premium_subscription(request: HttpRequest) -> JsonResponse:
  """Crea suscripción Pro ($69 MXN/mes) en Mercado Pago."""
  user = _bearer_user(request)
  if not user:
    return JsonResponse({"error": "Token requerido"}, status=401)

  mp_token = getattr(settings, "MP_ACCESS_TOKEN", "")
  if not mp_token:
    return JsonResponse({"error": "Mercado Pago no está configurado en el servidor."}, status=503)

  profile = getattr(user, "profile", None)
  if profile is None:
    profile = Profile.objects.create(user=user, display_name=user.first_name or user.username)

  # Reutiliza un checkout pendiente para no crear suscripciones duplicadas si
  # la persona vuelve a pulsar el botón o recarga la página.
  if profile.mp_preapproval_id:
    existing = _mp_api_get(f"/preapproval/{profile.mp_preapproval_id}")
    if existing and str(existing.get("status") or "") == "pending":
      existing_init = str(
        existing.get("init_point") or existing.get("sandbox_init_point") or ""
      )
      if existing_init:
        return JsonResponse(
          {
            "ok": True,
            "preapprovalId": profile.mp_preapproval_id,
            "initPoint": existing_init,
            "plan": "pro",
            "reused": True,
          }
        )
    if existing and str(existing.get("status") or "") == "authorized":
      return JsonResponse(
        {"error": "Tu suscripción Pro ya está activa."}, status=409
      )

  public_base = (getattr(settings, "PUBLIC_SITE_URL", "") or "").rstrip("/")
  back_url = (
    f"{public_base}/cuenta?plan=pro&pago=mp"
    if public_base
    else "https://www.mercadopago.com.mx"
  )
  payload = {
    "reason": "Tarifapp Pro mensual",
    "auto_recurring": {
      "frequency": 1,
      "frequency_type": "months",
      "transaction_amount": int(getattr(settings, "PREMIUM_PLAN_PRICE_MXN", 69)),
      "currency_id": "MXN",
    },
    "back_url": back_url,
    "payer_email": user.email,
    "external_reference": f"plan:pro:user:{user.id}",
    "status": "pending",
  }
  notification_url = getattr(settings, "MP_WEBHOOK_URL", "")
  if notification_url:
    payload["notification_url"] = notification_url

  try:
    resp = requests.post(
      "https://api.mercadopago.com/preapproval",
      json=payload,
      headers=_mp_headers(mp_token),
      timeout=15,
    )
  except Exception:
    logger.exception("No se pudo crear suscripción premium")
    return JsonResponse({"error": "No se pudo conectar con Mercado Pago."}, status=502)

  if not resp.ok:
    logger.warning("MP preapproval error: %s %s", resp.status_code, resp.text[:500])
    return JsonResponse({"error": "Mercado Pago rechazó la creación de la suscripción."}, status=502)

  data = resp.json()
  preapproval_id = str(data.get("id") or "")
  init_point = str(data.get("init_point") or data.get("sandbox_init_point") or "")
  if preapproval_id:
    profile.mp_preapproval_id = preapproval_id
    profile.save(update_fields=["mp_preapproval_id", "updated_at"])
  return JsonResponse({"ok": True, "preapprovalId": preapproval_id, "initPoint": init_point, "plan": "pro"})


@csrf_exempt
@require_POST
def create_plan_pass_checkout(request: HttpRequest) -> JsonResponse:
  """Crea un pago único ($25 MXN) para activar el Pase diario por 24 horas."""
  user = _bearer_user(request)
  if not user:
    return JsonResponse({"error": "Token requerido"}, status=401)

  mp_token = getattr(settings, "MP_ACCESS_TOKEN", "")
  if not mp_token:
    return JsonResponse({"error": "Mercado Pago no está configurado en el servidor."}, status=503)

  profile = getattr(user, "profile", None)
  if profile is None:
    profile = Profile.objects.create(user=user, display_name=user.first_name or user.username)

  amount = int(getattr(settings, "PLAN_PASS_PRICE_MXN", 25))
  public_base = (getattr(settings, "PUBLIC_SITE_URL", "") or "").rstrip("/")
  back_url = f"{public_base}/cuenta?plan=pass&pago=mp" if public_base else ""
  token = secrets.token_urlsafe(18).replace("-", "").replace("_", "")[:32]
  pref = {
    "items": [
      {
        "title": "Tarifapp Pase diario (24 horas, sin marca de agua + logotipo)",
        "quantity": 1,
        "currency_id": "MXN",
        "unit_price": amount,
      }
    ],
    "external_reference": f"plan:pass:user:{user.id}:{token}",
    "metadata": {"plan": "pass", "user_id": user.id, "token": token},
  }
  if back_url:
    pref["back_urls"] = {"success": back_url, "pending": back_url, "failure": back_url}
    pref["auto_return"] = "approved"
  notification_url = getattr(settings, "MP_WEBHOOK_URL", "")
  if notification_url:
    pref["notification_url"] = notification_url

  try:
    resp = requests.post(
      "https://api.mercadopago.com/checkout/preferences",
      json=pref,
      headers=_mp_headers(mp_token),
      timeout=15,
    )
  except Exception:
    logger.exception("No se pudo crear checkout del pase")
    return JsonResponse({"error": "No se pudo conectar con Mercado Pago."}, status=502)

  if not resp.ok:
    logger.warning("MP pass checkout error: %s %s", resp.status_code, resp.text[:500])
    return JsonResponse({"error": "Mercado Pago rechazó la creación del pago."}, status=502)

  data = resp.json()
  init_point = str(data.get("init_point") or data.get("sandbox_init_point") or "")
  profile.mp_pass_token = token
  profile.save(update_fields=["mp_pass_token", "updated_at"])
  return JsonResponse({"ok": True, "initPoint": init_point, "plan": "pass", "amountMxn": amount})


@csrf_exempt
@require_POST
def sync_payment_status(request: HttpRequest) -> JsonResponse:
  """Concilia el plan con Mercado Pago al volver del checkout.

  Sirve como respaldo del webhook: si la notificación tarda o se pierde, la
  cuenta consulta el estado real y activa el plan en segundos.
  """
  user = _bearer_user(request)
  if not user:
    return JsonResponse({"error": "Token requerido"}, status=401)
  profile = getattr(user, "profile", None)
  if profile is None:
    profile = Profile.objects.create(
      user=user, display_name=user.first_name or user.username
    )

  if profile.mp_preapproval_id:
    _sync_preapproval(profile.mp_preapproval_id)
    profile.refresh_from_db()
  _sync_pending_pass(profile)
  profile.refresh_from_db()

  return JsonResponse(
    {
      "ok": True,
      "plan": profile.plan or "free",
      "planActive": _plan_active(profile),
      "planActiveUntil": (
        profile.plan_active_until.isoformat()
        if profile.plan_active_until
        else None
      ),
      "mpSubscriber": profile.mp_subscriber,
    }
  )


# --- Endpoints existentes (se mantienen por compatibilidad) ---

@csrf_exempt
@require_POST
def save_quote(request: HttpRequest) -> JsonResponse:
  """Guarda una cotización para un usuario autenticado."""
  user = _bearer_user(request)
  if not user:
    return JsonResponse({"error": "Token requerido"}, status=401)
  payload, error = _json_payload(request)
  if error:
    return error
  input_data = payload.get("input") if isinstance(payload, dict) else None
  result_data = payload.get("result") if isinstance(payload, dict) else None
  currency = payload.get("currency", "MXN") if isinstance(payload, dict) else "MXN"
  tier = payload.get("tier", "recomendada") if isinstance(payload, dict) else "recomendada"
  name = payload.get("name", "") if isinstance(payload, dict) else ""
  if not input_data or not result_data:
    return JsonResponse({"error": "input y result son requeridos"}, status=400)
  last_folio = SavedQuote.objects.filter(user=user).aggregate(max_folio=models.Max("folio"))["max_folio"] or 0
  saved = SavedQuote.objects.create(user=user, folio=last_folio + 1, name=name, input=input_data, result=result_data, currency=currency, tier=tier)
  return JsonResponse({"id": saved.id, "folio": saved.folio, "created_at": saved.created_at.isoformat()})


@require_GET
def list_saved_quotes(request: HttpRequest) -> JsonResponse:
  user = _bearer_user(request)
  if not user:
    return JsonResponse({"error": "Token requerido"}, status=401)
  quotes = SavedQuote.objects.filter(user=user).values("id", "folio", "name", "currency", "tier", "created_at", "updated_at", "input__projectType", "result__options__recomendada__total")
  data = [{"id": q["id"], "folio": q["folio"], "name": q["name"], "currency": q["currency"], "tier": q["tier"], "created_at": q["created_at"].isoformat() if q["created_at"] else None, "project_type": q["input__projectType"], "total": q["result__options__recomendada__total"]} for q in quotes]
  return JsonResponse({"quotes": data})


@require_GET
def export_saved_quotes(request: HttpRequest) -> HttpResponse:
  user = _bearer_user(request)
  if not user:
    return JsonResponse({"error": "Token requerido"}, status=401)
  quotes = SavedQuote.objects.filter(user=user).order_by("-created_at")
  if request.GET.get("format", "csv").lower() == "excel":
    return _export_excel(quotes)
  return _export_csv(quotes)


def _export_csv(quotes) -> HttpResponse:
  response = HttpResponse(content_type="text/csv; charset=utf-8")
  response["Content-Disposition"] = 'attachment; filename="cotizaciones.csv"'
  writer = csv.writer(response)
  writer.writerow(["Folio", "Nombre", "Fecha", "Moneda", "Opción", "Tipo de proyecto", "Cliente", "Total", "Anticipo (50%)"])
  for q in quotes:
    option = q.result.get("options", {}).get(q.tier, q.result.get("options", {}).get("recomendada", {}))
    writer.writerow([q.folio, q.name or "", q.created_at.strftime("%Y-%m-%d %H:%M"), q.currency, q.tier, q.input.get("projectType", ""), q.input.get("clientName", ""), option.get("total", 0), option.get("deposit", 0)])
  return response


def _export_excel(quotes) -> HttpResponse:
  from openpyxl import Workbook
  from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
  wb = Workbook(); ws = wb.active; ws.title = "Cotizaciones"
  header_font = Font(bold=True, color="FFFFFF"); header_fill = PatternFill(start_color="1D1D1F", end_color="1D1D1F", fill_type="solid")
  thin = Side(style="thin"); border = Border(left=thin, right=thin, top=thin, bottom=thin)
  headers = ["Folio", "Nombre", "Fecha", "Moneda", "Opción", "Tipo de proyecto", "Cliente", "Total", "Anticipo (50%)"]
  for col, header in enumerate(headers, 1):
    cell = ws.cell(row=1, column=col, value=header); cell.font = header_font; cell.fill = header_fill; cell.alignment = Alignment(horizontal="center"); cell.border = border
  for row_idx, q in enumerate(quotes, 2):
    option = q.result.get("options", {}).get(q.tier, q.result.get("options", {}).get("recomendada", {}))
    row = [q.folio, q.name or "", q.created_at.strftime("%Y-%m-%d %H:%M"), q.currency, q.tier, q.input.get("projectType", ""), q.input.get("clientName", ""), option.get("total", 0), option.get("deposit", 0)]
    for col_idx, value in enumerate(row, 1):
      cell = ws.cell(row=row_idx, column=col_idx, value=value); cell.border = border
  response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
  response["Content-Disposition"] = 'attachment; filename="cotizaciones.xlsx"'
  wb.save(response); return response


@csrf_exempt
@require_POST
def shared_quote(request: HttpRequest) -> JsonResponse:
  payload, error = _json_payload(request)
  if error:
    return error
  if not isinstance(payload, dict) or not payload.get("input") or not payload.get("result"):
    return JsonResponse({"error": "input y result son requeridos"}, status=400)
  token = secrets.token_urlsafe(18).replace("-", "").replace("_", "")[:32]
  expires_days = payload.get("expires_days", 30)
  expires_at = timezone.now() + timezone.timedelta(days=max(1, min(int(expires_days), 365))) if expires_days else None
  SharedQuote.objects.create(token=token, payload={"input": payload.get("input"), "result": payload.get("result"), "currency": payload.get("currency","MXN"), "tier": payload.get("tier","recomendada")}, expires_at=expires_at)
  base = (getattr(settings, "PUBLIC_SITE_URL", "") or "").rstrip("/")
  return JsonResponse({"token": token, "url": f"{base}/q/{token}" if base else f"/q/{token}"})


@require_GET
def get_shared_quote(request: HttpRequest, token: str) -> JsonResponse:
  try:
    sq = SharedQuote.objects.get(token=token)
  except SharedQuote.DoesNotExist:
    return JsonResponse({"error": "Cotización no encontrada."}, status=404)
  if sq.expires_at and sq.expires_at < timezone.now():
    return JsonResponse({"error": "Esta cotización expiró."}, status=410)
  sq.view_count = (sq.view_count or 0) + 1
  sq.last_viewed_at = timezone.now()
  sq.save(update_fields=["view_count", "last_viewed_at"])
  return JsonResponse(sq.payload)
