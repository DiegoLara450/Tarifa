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
from django.db import models
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from rest_framework.authentication import TokenAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request

from accounts.models import AuthToken, Profile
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
        "agent": "POST /api/quotes/agent",
        "legal": "POST /api/quotes/legal",
      },
    }
  )


@require_GET
def health(request: HttpRequest) -> JsonResponse:
  return JsonResponse({"status": "ok", "service": "tarifa-api", "currency": CURRENCY})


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


AGENT_MESSAGE_MAX_LENGTH = 1200
AGENT_HISTORY_MAX_ENTRIES = 8
AGENT_HISTORY_ENTRY_MAX_LENGTH = 2000


def _agent_client_key(request: HttpRequest) -> str:
  forwarded = request.headers.get("X-Forwarded-For", "")
  ip = forwarded.split(",")[0].strip() if forwarded else ""
  if not ip:
    ip = request.META.get("REMOTE_ADDR", "unknown")
  return hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]


def _agent_rate_limited(request: HttpRequest) -> bool:
  per_minute = int(getattr(settings, "AGENT_RATE_LIMIT_PER_MINUTE", 10) or 0)
  per_day = int(getattr(settings, "AGENT_RATE_LIMIT_PER_DAY", 100) or 0)
  if per_minute <= 0 and per_day <= 0:
    return False
  client_key = _agent_client_key(request)
  limited = False
  if per_minute > 0:
    key = f"agent-rate:min:{client_key}:{int(time.time() // 60)}"
    count = cache.get(key, 0) + 1
    cache.set(key, count, timeout=120)
    limited = limited or count > per_minute
  if per_day > 0:
    key = f"agent-rate:day:{client_key}:{timezone.now().strftime('%Y%m%d')}"
    count = cache.get(key, 0) + 1
    cache.set(key, count, timeout=60 * 60 * 24)
    limited = limited or count > per_day
  return limited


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


def _validate_agent_payload(
  payload: Any,
) -> tuple[str, list[dict[str, str]], dict[str, str]]:
  fields: dict[str, str] = {}
  message = ""
  history: list[dict[str, str]] = []
  if not isinstance(payload, dict):
    return "", [], {"_": "El cuerpo debe ser un objeto JSON."}

  raw_message = payload.get("message")
  if not isinstance(raw_message, str) or not raw_message.strip():
    fields["message"] = "Escribe una pregunta."
  elif len(raw_message.strip()) > AGENT_MESSAGE_MAX_LENGTH:
    fields["message"] = (
      f"Tu mensaje supera los {AGENT_MESSAGE_MAX_LENGTH} caracteres."
    )
  else:
    message = raw_message.strip()

  raw_history = payload.get("history", [])
  if raw_history is None:
    raw_history = []
  if not isinstance(raw_history, list):
    fields["history"] = "El historial debe ser una lista."
  elif len(raw_history) > AGENT_HISTORY_MAX_ENTRIES:
    fields["history"] = (
      f"El historial supera los {AGENT_HISTORY_MAX_ENTRIES} mensajes."
    )
  else:
    for item in raw_history:
      content = item.get("content") if isinstance(item, dict) else None
      role = item.get("role") if isinstance(item, dict) else None
      if role not in {"user", "assistant"} or not isinstance(content, str) or not content.strip():
        fields["history"] = "Cada mensaje necesita role (user o assistant) y content."
        history = []
        break
      if len(content.strip()) > AGENT_HISTORY_ENTRY_MAX_LENGTH:
        fields["history"] = "Un mensaje del historial es demasiado largo."
        history = []
        break
      history.append({"role": role, "content": content.strip()})

  return message, history, fields


@csrf_exempt
@require_POST
def quote_agent_chat(request: HttpRequest) -> JsonResponse:
  if request.content_type != "application/json":
    return JsonResponse({"error": "Envía el cuerpo como application/json."}, status=415)

  payload, error = _json_payload(request)
  if error:
    return error

  message, history, fields = _validate_agent_payload(payload)
  if fields:
    return JsonResponse({"error": "Revisa los campos marcados.", "fields": fields}, status=400)

  try:
    from .agent import (
      AgentNotConfigured,
      AgentUnavailable,
      run_quote_agent,
      sanitize_agent_context,
    )
  except ImportError:
    logger.exception("Strands no está disponible en el servidor.")
    return JsonResponse(
      {"error": "El asistente no está disponible en este servidor."}, status=503
    )

  context = sanitize_agent_context(payload.get("context") if isinstance(payload, dict) else None)

  if _agent_rate_limited(request):
    response = JsonResponse(
      {
        "error": "Has alcanzado el límite del asistente por ahora. "
        "Intenta de nuevo en un rato."
      },
      status=429,
    )
    response["Retry-After"] = "60"
    return response

  try:
    answer, model_id = run_quote_agent(message, history, context)
  except AgentNotConfigured:
    return JsonResponse(
      {"error": "El asistente todavía no está configurado en este servidor."},
      status=503,
    )
  except AgentUnavailable:
    logger.warning("El agente Strands no pudo completar la solicitud.")
    return JsonResponse(
      {"error": "El asistente no pudo responder ahora. Intenta de nuevo."},
      status=502,
    )
  except Exception:
    logger.exception("Error inesperado del agente Strands.")
    return JsonResponse(
      {"error": "El asistente no pudo responder ahora. Intenta de nuevo."},
      status=502,
    )

  return JsonResponse({"answer": answer, "provider": "strands", "model": model_id})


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
      legal_review_is_configured,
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

  if not legal_review_is_configured():
    return JsonResponse(
      {
        "available": False,
        "error": "La revisión legal todavía no está configurada en este servidor.",
        "disclaimer": LEGAL_DISCLAIMER,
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

  # Marcar pago aprobado (best-effort)
  if "payment" in str(topic) and data_id and getattr(settings, "MP_ACCESS_TOKEN", ""):
    try:
      resp = requests.get(
        f"https://api.mercadopago.com/v1/payments/{data_id}",
        headers=_mp_headers(settings.MP_ACCESS_TOKEN),
        timeout=15,
      )
      if resp.ok:
        p = resp.json()
        ext = str(p.get("external_reference") or "")
        status = str(p.get("status") or "")
        if ext.startswith("plan:pass:user:"):
          # pago único del Pase diario (24 horas)
          if status == "approved":
            try:
              user_id = int(ext.split(":")[3])
              from accounts.models import Profile as _P
              prof = _P.objects.filter(user_id=user_id).first()
              if prof and prof.plan != "pro":
                hours = int(getattr(settings, "PLAN_PASS_DURATION_HOURS", 24) or 24)
                now = timezone.now()
                base = now
                current_until = getattr(prof, "plan_active_until", None)
                if current_until and current_until > now:
                  base = current_until
                prof.plan = "pass"
                prof.plan_active_until = base + timezone.timedelta(hours=hours)
                prof.save(update_fields=["plan", "plan_active_until", "updated_at"])
            except Exception:
              logger.exception("No se pudo activar pase")
        elif ext:
          PaymentLink.objects.filter(token=ext).update(
            status="paid" if status == "approved" else "pending",
            mp_payment_id=str(p.get("id") or data_id),
            updated_at=timezone.now(),
          )
    except Exception:
      logger.exception("Error consultando pago MP")

  # Preapproval (suscripción premium) - se confirma por webhook
  if "preapproval" in str(topic):
    preapproval_id = str(data_id or "")
    if preapproval_id:
      # Si no tenemos token de plataforma, no podemos consultar estado; dejamos registro mínimo.
      status = ""
      if getattr(settings, "MP_ACCESS_TOKEN", ""):
        try:
          r = requests.get(
            f"https://api.mercadopago.com/preapproval/{preapproval_id}",
            headers=_mp_headers(settings.MP_ACCESS_TOKEN),
            timeout=15,
          )
          if r.ok:
            status = str(r.json().get("status") or "")
        except Exception:
          logger.exception("Error consultando preapproval MP")
      if status == "authorized":
        Profile.objects.filter(mp_preapproval_id=preapproval_id).update(
          mp_subscriber=True, plan="pro", plan_active_until=timezone.now() + timezone.timedelta(days=35)
        )
      elif status in {"cancelled", "paused"}:
        Profile.objects.filter(mp_preapproval_id=preapproval_id).update(
          mp_subscriber=False, plan="free", plan_active_until=None
        )

  return JsonResponse({"ok": True})


@api_view(["POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def create_premium_subscription(request: Request) -> JsonResponse:
  """Crea suscripción Pro ($69 MXN/mes) en Mercado Pago."""
  mp_token = getattr(settings, "MP_ACCESS_TOKEN", "")
  if not mp_token:
    return JsonResponse({"error": "Mercado Pago no está configurado en el servidor."}, status=503)

  profile = getattr(request.user, "profile", None)
  if profile is None:
    profile = Profile.objects.create(user=request.user, display_name=request.user.first_name or request.user.username)

  public_base = (getattr(settings, "PUBLIC_SITE_URL", "") or "").rstrip("/")
  back_url = f"{public_base}/cuenta?plan=pro" if public_base else "https://www.mercadopago.com.mx"
  payload = {
    "reason": "Tarifapp Pro mensual",
    "auto_recurring": {
      "frequency": 1,
      "frequency_type": "months",
      "transaction_amount": int(getattr(settings, "PREMIUM_PLAN_PRICE_MXN", 69)),
      "currency_id": "MXN",
    },
    "back_url": back_url,
    "payer_email": request.user.email,
    "external_reference": f"plan:pro:user:{request.user.id}",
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


@api_view(["POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def create_plan_pass_checkout(request: Request) -> JsonResponse:
  """Crea un pago único ($25 MXN) para activar el Pase diario por 24 horas."""
  mp_token = getattr(settings, "MP_ACCESS_TOKEN", "")
  if not mp_token:
    return JsonResponse({"error": "Mercado Pago no está configurado en el servidor."}, status=503)

  profile = getattr(request.user, "profile", None)
  if profile is None:
    profile = Profile.objects.create(user=request.user, display_name=request.user.first_name or request.user.username)

  amount = int(getattr(settings, "PLAN_PASS_PRICE_MXN", 25))
  public_base = (getattr(settings, "PUBLIC_SITE_URL", "") or "").rstrip("/")
  back_url = f"{public_base}/cuenta?plan=pass" if public_base else ""
  token = secrets.token_urlsafe(18).replace("-", "").replace("_", "")[:32]
  pref = {
    "items": [
      {
        "title": "Tarifapp Pase diario (24 horas, sin marca de agua + IA)",
        "quantity": 1,
        "currency_id": "MXN",
        "unit_price": amount,
      }
    ],
    "external_reference": f"plan:pass:user:{request.user.id}:{token}",
    "metadata": {"plan": "pass", "user_id": request.user.id, "token": token},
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
  return JsonResponse({"ok": True, "initPoint": init_point, "plan": "pass", "amountMxn": amount})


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
