from __future__ import annotations

import hmac
import json
import secrets
import logging
from functools import wraps
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django.utils.http import urlsafe_base64_encode
from django.utils.encoding import force_bytes
from django.core.mail import EmailMessage, send_mail
from django_ratelimit.decorators import ratelimit

from quotes.insights import summarize_quotes

from .auth import issue_token, rotate_token, token_required, user_from_request
from .cv_text import extract_text
from .insights import summarize_research
from .jobs import recommend
from .models import CV, ContactMessage
from .serializers import (
  apply_profile,
  cv_payload,
  ensure_profile,
  profile_payload,
  user_payload,
)

ALLOWED_CV = {".pdf", ".doc", ".docx", ".txt", ".rtf", ".md"}
CV_MAX_BYTES = 5 * 1024 * 1024


def ratelimit_json(rate: str, key: str = "ip"):
  """Aplica django-ratelimit y responde 429 en JSON en vez de HTML."""

  def decorator(view):
    @wraps(view)
    @ratelimit(key=key, rate=rate, method="POST", block=False)
    def wrapped(request: HttpRequest, *args, **kwargs):
      if getattr(request, "limited", False):
        return JsonResponse(
          {
            "error": (
              "Demasiados intentos seguidos. Espera unos minutos e "
              "inténtalo de nuevo."
            )
          },
          status=429,
        )
      return view(request, *args, **kwargs)

    return wrapped

  return decorator


def _json_body(request: HttpRequest) -> tuple[dict[str, Any] | None, JsonResponse | None]:
  if (request.content_type or "").split(";")[0].strip() != "application/json":
    return None, JsonResponse(
      {"error": "Envía el cuerpo como application/json."}, status=415
    )
  try:
    data = json.loads(request.body.decode("utf-8"))
  except (json.JSONDecodeError, UnicodeDecodeError):
    return None, JsonResponse({"error": "El JSON no es válido."}, status=400)
  if not isinstance(data, dict):
    return None, JsonResponse({"error": "El JSON debe ser un objeto."}, status=400)
  return data, None


@require_GET
def session(request: HttpRequest) -> JsonResponse:
  user = user_from_request(request)
  if user is None:
    return JsonResponse({"authenticated": False})
  profile = ensure_profile(user)
  return JsonResponse({"authenticated": True, "user": user_payload(user, profile)})


@csrf_exempt
@require_POST
@ratelimit_json("10/h")
def register(request: HttpRequest) -> JsonResponse:
  data, error = _json_body(request)
  if error:
    return error

  email = str(data.get("email") or "").strip().lower()
  password = str(data.get("password") or "")
  name = str(data.get("name") or "").strip()[:120]

  fields: dict[str, str] = {}
  if not email:
    fields["email"] = "Escribe tu correo."
  elif len(email) > 150:
    fields["email"] = "Ese correo es demasiado largo."
  else:
    try:
      validate_email(email)
    except ValidationError:
      fields["email"] = "Ese correo no parece válido."
  if len(password) < 8:
    fields["password"] = "Usa al menos 8 caracteres."
  if fields:
    return JsonResponse(
      {"error": "Revisa los campos marcados.", "fields": fields}, status=400
    )

  if User.objects.filter(
    Q(username__iexact=email) | Q(email__iexact=email)
  ).exists():
    return JsonResponse(
      {"error": "Ya existe una cuenta con ese correo.", "fields": {"email": "Ya está registrado."}},
      status=409,
    )

  user = User.objects.create_user(
    username=email,
    email=email,
    password=password,
    first_name=name,
  )
  profile = ensure_profile(user)
  if name:
    profile.display_name = name
    profile.save(update_fields=["display_name"])
  token = issue_token(user)
  return JsonResponse(
    {"token": token, "user": user_payload(user, profile)}, status=201
  )


@csrf_exempt
@require_POST
@ratelimit_json("30/m")
def login(request: HttpRequest) -> JsonResponse:
  data, error = _json_body(request)
  if error:
    return error

  email = str(data.get("email") or "").strip().lower()
  password = str(data.get("password") or "")
  if not email or not password:
    return JsonResponse(
      {
        "error": "Escribe tu correo y contraseña.",
        "fields": {
          **({"email": "Escribe tu correo."} if not email else {}),
          **({"password": "Escribe tu contraseña."} if not password else {}),
        },
      },
      status=400,
    )

  user = User.objects.filter(email__iexact=email).first()
  username = user.username if user else email
  authenticated = authenticate(request, username=username, password=password)
  if authenticated is None or not authenticated.is_active:
    return JsonResponse(
      {"error": "Correo o contraseña incorrectos."}, status=401
    )

  profile = ensure_profile(authenticated)
  token = issue_token(authenticated)
  return JsonResponse(
    {"token": token, "user": user_payload(authenticated, profile)}
  )


@csrf_exempt
@require_POST
def logout(request: HttpRequest) -> JsonResponse:
  user = user_from_request(request)
  if user is not None:
    from .models import AuthToken

    AuthToken.objects.filter(user=user).delete()
  return JsonResponse({"ok": True})


def _cancel_mp_preapproval(preapproval_id: str) -> str | None:
  """Cancela una suscripción Pro antes de borrar la cuenta.

  Devuelve un mensaje de error si no se pudo confirmar la cancelación; en ese
  caso no borramos nada para evitar que Mercado Pago siga cobrando a una
  cuenta que ya no existe.
  """
  token = getattr(settings, "MP_ACCESS_TOKEN", "")
  if not token:
    return (
      "No podemos cancelar tu suscripción porque Mercado Pago no está "
      "configurado. Escríbenos por /contacto."
    )

  headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
  try:
    check = requests.get(
      f"https://api.mercadopago.com/preapproval/{preapproval_id}",
      headers=headers,
      timeout=15,
    )
  except requests.RequestException:
    logger.warning("No se pudo consultar la preaprobación de Mercado Pago.", exc_info=True)
    return (
      "No pudimos confirmar el estado de tu suscripción con Mercado Pago. "
      "Inténtalo de nuevo en unos minutos."
    )

  if check.status_code == 404:
    return None
  if not check.ok:
    logger.warning("MP preapproval lookup failed: %s", check.status_code)
    return (
      "Mercado Pago no respondió al cancelar tu suscripción. Inténtalo más "
      "tarde o escríbenos por /contacto."
    )

  status = str((check.json() or {}).get("status") or "")
  if status in {"cancelled", "paused", "finished"}:
    return None

  try:
    response = requests.put(
      f"https://api.mercadopago.com/preapproval/{preapproval_id}",
      json={"status": "cancelled"},
      headers=headers,
      timeout=15,
    )
  except requests.RequestException:
    logger.warning("No se pudo cancelar la preaprobación de Mercado Pago.", exc_info=True)
    return (
      "No pudimos cancelar tu suscripción con Mercado Pago. Inténtalo de "
      "nuevo en unos minutos."
    )

  if not response.ok:
    logger.warning("MP preapproval cancel failed: %s", response.status_code)
    return (
      "Mercado Pago rechazó la cancelación de tu suscripción. Escríbenos por "
      "/contacto para resolverlo antes de borrar la cuenta."
    )
  return None


@csrf_exempt
@require_POST
@ratelimit_json("5/h")
@token_required
def delete_account(request: HttpRequest) -> JsonResponse:
  """Borra la cuenta y sus datos personales, con confirmación explícita."""
  user: User = request.user  # type: ignore[attr-defined]
  data, error = _json_body(request)
  if error:
    return error

  password = str(data.get("password") or "")
  confirm = str(data.get("confirm") or "").strip().upper()
  if confirm != "ELIMINAR":
    return JsonResponse(
      {"error": "Escribe ELIMINAR para confirmar que quieres borrar tu cuenta."},
      status=400,
    )
  if not password or not user.check_password(password):
    return JsonResponse({"error": "La contraseña no es correcta."}, status=403)

  profile = getattr(user, "profile", None)
  if profile is not None and profile.mp_preapproval_id:
    cancel_error = _cancel_mp_preapproval(profile.mp_preapproval_id)
    if cancel_error:
      return JsonResponse({"error": cancel_error}, status=502)

  cv_record = getattr(profile, "cv", None) if profile else None
  if cv_record is not None and cv_record.file:
    try:
      cv_record.file.delete(save=False)
    except Exception:
      logger.warning("No se pudo borrar el archivo del CV al cerrar la cuenta.", exc_info=True)

  # Los links de pago no se borran en cascada (user usa SET_NULL); los
  # eliminamos para no conservar copias de datos de cobro.
  from quotes.models import PaymentLink

  PaymentLink.objects.filter(user=user).delete()
  ContactMessage.objects.filter(email__iexact=user.email).delete()
  user.delete()
  return JsonResponse({"ok": True, "message": "Tu cuenta y tus datos se eliminaron."})


@csrf_exempt
@require_http_methods(["GET", "PUT", "PATCH"])
@token_required
def profile(request: HttpRequest) -> JsonResponse:
  user: User = request.user # type: ignore[attr-defined]
  profile_obj = ensure_profile(user)

  if request.method == "GET":
    return JsonResponse({"profile": profile_payload(profile_obj)})

  data, error = _json_body(request)
  if error:
    return error
  try:
    apply_profile(profile_obj, data)
  except ValueError as exc:
    return JsonResponse({"error": str(exc)}, status=400)

  if "name" in data and str(data["name"]).strip():
    user.first_name = str(data["name"]).strip()[:120]
    user.save(update_fields=["first_name"])
    profile_obj.display_name = user.first_name
    profile_obj.save(update_fields=["display_name"])

  return JsonResponse(
    {"profile": profile_payload(profile_obj), "user": user_payload(user, profile_obj)}
  )


@csrf_exempt
@require_http_methods(["POST", "DELETE"])
@token_required
def cv(request: HttpRequest) -> JsonResponse:
  user: User = request.user # type: ignore[attr-defined]
  profile_obj = ensure_profile(user)
  existing = CV.objects.filter(profile=profile_obj).first()

  if request.method == "DELETE":
    if existing:
      try:
        existing.file.delete(save=False)
      except Exception:
        logger.warning("No se pudo borrar el archivo físico del CV.", exc_info=True)
      existing.delete()
    return JsonResponse({"cv": None})

  upload = request.FILES.get("file")
  if upload is None:
    return JsonResponse({"error": "Adjunta tu CV en el campo file."}, status=400)

  suffix = Path(upload.name or "").suffix.lower()
  if suffix not in ALLOWED_CV:
    return JsonResponse(
      {"error": "Sube un PDF, DOC, DOCX o TXT."}, status=400
    )
  if upload.size > CV_MAX_BYTES:
    return JsonResponse(
      {"error": "El CV supera los 5 MB. Comprime el archivo."}, status=400
    )

  raw = upload.read()
  text = extract_text(upload.name or "cv", raw)
  upload.seek(0)

  if existing:
    try:
      existing.file.delete(save=False)
    except Exception:
      logger.warning("No se pudo borrar el CV anterior.", exc_info=True)
    existing.delete()

  record = CV.objects.create(
    profile=profile_obj,
    file=upload,
    data=raw,
    original_name=(upload.name or "cv")[:255],
    size=upload.size,
    content_type=(upload.content_type or "")[:120],
    text=text,
  )
  return JsonResponse({"cv": cv_payload(record)}, status=201)


@require_GET
@token_required
def cv_file(request: HttpRequest) -> HttpResponse:
  """Descarga el CV guardado, aunque el disco del servidor se haya reiniciado."""
  user: User = request.user  # type: ignore[attr-defined]
  profile_obj = ensure_profile(user)
  record = CV.objects.filter(profile=profile_obj).first()
  if record is None:
    return JsonResponse({"error": "Todavía no has subido un CV."}, status=404)

  raw = bytes(record.data or b"")
  if not raw and record.file:
    try:
      record.file.open("rb")
      raw = record.file.read()
    except Exception:
      logger.warning("No se pudo leer el archivo físico del CV.", exc_info=True)
      raw = b""
    finally:
      try:
        record.file.close()
      except Exception:
        pass

  if not raw:
    return JsonResponse(
      {"error": "El archivo ya no está disponible. Vuelve a subirlo."},
      status=404,
    )

  response = HttpResponse(
    raw, content_type=record.content_type or "application/octet-stream"
  )
  filename = quote(record.original_name or "cv")
  response["Content-Disposition"] = f"attachment; filename*=UTF-8''{filename}"
  return response


@require_GET
def recommendations(request: HttpRequest) -> JsonResponse:
  user = user_from_request(request)
  if user is None:
    return JsonResponse(
      {"error": "Inicia sesión para ver recomendaciones."}, status=401
    )
  profile_obj = ensure_profile(user)
  cv_obj = CV.objects.filter(profile=profile_obj).first()
  return JsonResponse(recommend(profile_obj, cv_obj))


def _insights_token(request: HttpRequest) -> str:
  header = request.headers.get("Authorization", "")
  if header.startswith("Bearer "):
    return header[7:].strip()
  return request.headers.get("X-Insights-Token", "").strip()


@csrf_exempt
@require_POST
@ratelimit_json("10/h")
def contact(request: HttpRequest) -> JsonResponse:
  """Formulario público de contacto. Guarda el mensaje y avisa por correo."""
  data, error = _json_body(request)
  if error:
    return error

  # Honeypot: los bots suelen rellenar este campo oculto.
  if str(data.get("website") or "").strip():
    return JsonResponse({"ok": True}, status=201)

  name = str(data.get("name") or "").strip()[:120]
  email = str(data.get("email") or "").strip().lower()
  message = str(data.get("message") or "").strip()
  page = str(data.get("page") or "").strip()[:200]

  fields: dict[str, str] = {}
  if not email:
    fields["email"] = "Escribe tu correo."
  else:
    try:
      validate_email(email)
    except ValidationError:
      fields["email"] = "Ese correo no parece válido."
  if len(message) < 20:
    fields["message"] = "Cuéntanos un poco más (mínimo 20 caracteres)."
  elif len(message) > 4000:
    fields["message"] = "El mensaje es demasiado largo (máximo 4,000 caracteres)."
  if fields:
    return JsonResponse(
      {"error": "Revisa los campos marcados.", "fields": fields}, status=400
    )

  record = ContactMessage.objects.create(
    name=name, email=email, message=message, page=page
  )

  if getattr(settings, "EMAIL_DELIVERY_CONFIGURED", False):
    recipient = getattr(settings, "CONTACT_EMAIL", "") or settings.DEFAULT_FROM_EMAIL
    if recipient:
      try:
        EmailMessage(
          subject=f"Contacto Tarifapp · {email}",
          body=(
            f"Nombre: {name or '(sin nombre)'}\n"
            f"Correo: {email}\n"
            f"Página: {page or '(no indicada)'}\n\n"
            f"{message}\n\n"
            f"Mensaje #{record.pk} guardado en la base de Tarifapp."
          ),
          from_email=settings.DEFAULT_FROM_EMAIL,
          to=[recipient],
          reply_to=[email],
        ).send(fail_silently=True)
      except Exception:
        logger.warning("No se pudo enviar el aviso de contacto.", exc_info=True)

  return JsonResponse(
    {
      "ok": True,
      "message": (
        "Mensaje recibido. Te responderemos al correo que dejaste lo antes "
        "posible."
      ),
    },
    status=201,
  )


def _contact_inbox_error(request: HttpRequest) -> JsonResponse | None:
  expected = getattr(settings, "INSIGHTS_TOKEN", "")
  if not expected:
    return JsonResponse(
      {"error": "La bandeja de contacto no está configurada. Define INSIGHTS_TOKEN."},
      status=503,
    )
  provided = _insights_token(request) or request.headers.get("X-Contact-Token", "")
  if not provided or not hmac.compare_digest(provided, expected):
    return JsonResponse({"error": "Token inválido."}, status=401)
  return None


@require_GET
def contact_messages(request: HttpRequest) -> JsonResponse:
  """Bandeja interna de contacto, protegida con INSIGHTS_TOKEN."""
  error_response = _contact_inbox_error(request)
  if error_response:
    return error_response

  messages = [
    {
      "id": item.pk,
      "name": item.name,
      "email": item.email,
      "message": item.message,
      "page": item.page,
      "handled": item.handled,
      "createdAt": item.created_at.isoformat(),
    }
    for item in ContactMessage.objects.order_by("-created_at")[:200]
  ]
  return JsonResponse(
    {
      "messages": messages,
      "total": ContactMessage.objects.count(),
      "unhandled": ContactMessage.objects.filter(handled=False).count(),
    }
  )


@csrf_exempt
@require_POST
@ratelimit_json("120/m")
def contact_message_update(request: HttpRequest, message_id: int) -> JsonResponse:
  """Marca un mensaje como atendido o pendiente desde la bandeja interna."""
  error_response = _contact_inbox_error(request)
  if error_response:
    return error_response
  data, error = _json_body(request)
  if error:
    return error
  handled = bool(data.get("handled"))
  updated = ContactMessage.objects.filter(pk=message_id).update(handled=handled)
  if not updated:
    return JsonResponse({"error": "El mensaje no existe."}, status=404)
  return JsonResponse({"ok": True, "handled": handled})


@require_GET
def insights_overview(request: HttpRequest) -> JsonResponse:
  """Panel interno con agregados, protegido por INSIGHTS_TOKEN."""

  expected = getattr(settings, "INSIGHTS_TOKEN", "")
  if not expected:
    return JsonResponse(
      {
        "error": (
          "El panel de datos no está configurado. Define INSIGHTS_TOKEN "
          "en el backend."
        )
      },
      status=503,
    )

  provided = _insights_token(request)
  if not provided or not hmac.compare_digest(provided, expected):
    return JsonResponse({"error": "Token de datos inválido."}, status=401)

  try:
    days = int(request.GET.get("days", "90"))
  except (TypeError, ValueError):
    days = 90
  days = max(1, min(days, 3650))

  response = JsonResponse(
    {
      "quotes": summarize_quotes(days),
      "research": summarize_research(),
    }
  )
  response["Cache-Control"] = "no-store"
  return response


@csrf_exempt
@require_POST
@ratelimit_json("5/h")
def password_reset_request(request: HttpRequest) -> JsonResponse:
  """Solicita un email de restablecimiento de contraseña."""
  data, error = _json_body(request)
  if error:
    return error

  email = str(data.get("email") or "").strip().lower()
  if not email:
    return JsonResponse({"error": "Escribe tu correo.", "fields": {"email": "Requerido"}}, status=400)

  try:
    validate_email(email)
  except ValidationError:
    return JsonResponse({"error": "Correo inválido.", "fields": {"email": "Formato inválido"}}, status=400)

  if not getattr(settings, "EMAIL_DELIVERY_CONFIGURED", False):
    return JsonResponse(
      {
        "error": (
          "La recuperación por correo todavía no está habilitada. "
          "Puedes seguir usando tu cuenta si recuerdas tu contraseña."
        )
      },
      status=503,
    )

  user = User.objects.filter(email__iexact=email, is_active=True).first()
  # Siempre respondemos 200 para no revelar si el correo existe
  if user:
    token = default_token_generator.make_token(user)
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    base_url = getattr(settings, "PUBLIC_SITE_URL", "").rstrip("/")
    if not base_url:
      logger.warning("PUBLIC_SITE_URL no está configurado; no se envía enlace de reset.")
      return JsonResponse({"ok": True, "message": "Si el correo existe, recibirás instrucciones."})
    reset_url = f"{base_url}/cuenta#/reset/{uid}/{token}"
    
    try:
      send_mail(
        subject="Restablece tu contraseña · Tarifapp",
        message=f"Hola {user.first_name or user.username},\n\n"
            f"Pulsa el siguiente enlace para restablecer tu contraseña:\n{reset_url}\n\n"
            f"El enlace expira en 24 horas.\n\n"
            f"Si no solicitaste esto, ignora este correo.\n\n"
            f"— Tarifapp",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
        fail_silently=False,
      )
    except Exception:
      # No revelamos si la cuenta existe ni rompemos la respuesta por un
      # fallo del proveedor de correo; queda registrado para diagnóstico.
      logger.exception("No se pudo enviar el correo de restablecimiento.")
    else:
      logger.info(f"Email de restablecimiento enviado a {email}")

  return JsonResponse({"ok": True, "message": "Si el correo existe, recibirás instrucciones."})


@csrf_exempt
@require_POST
@ratelimit_json("10/h")
def password_reset_confirm(request: HttpRequest) -> JsonResponse:
  """Confirma el restablecimiento de contraseña con uid y token."""
  data, error = _json_body(request)
  if error:
    return error

  uid = str(data.get("uid") or "").strip()
  token = str(data.get("token") or "").strip()
  new_password = str(data.get("password") or "")

  if not uid or not token or not new_password:
    return JsonResponse(
      {"error": "uid, token y password son requeridos.", "fields": {}},
      status=400,
    )

  if len(new_password) < 8:
    return JsonResponse(
      {"error": "Usa al menos 8 caracteres.", "fields": {"password": "Muy corta"}},
      status=400,
    )

  try:
    from django.utils.http import urlsafe_base64_decode
    user_pk = urlsafe_base64_decode(uid).decode()
    user = User.objects.get(pk=user_pk)
  except (User.DoesNotExist, ValueError, TypeError, OverflowError):
    return JsonResponse({"error": "Enlace inválido o expirado."}, status=400)

  if not default_token_generator.check_token(user, token):
    return JsonResponse({"error": "Enlace inválido o expirado."}, status=400)

  user.set_password(new_password)
  user.save()
  # Rotar token de autenticación para invalidar sesiones previas
  from .auth import rotate_token
  new_token = rotate_token(user)

  return JsonResponse({"token": new_token, "message": "Contraseña actualizada. Sesión iniciada."})


logger = logging.getLogger(__name__)
