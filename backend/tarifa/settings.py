import os
import sys
from pathlib import Path

import dj_database_url
from corsheaders.defaults import default_headers
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

# Durante `manage.py test` apagamos límites y otros efectos que dependen de
# infraestructura para que la suite sea determinista.
TESTING = "test" in sys.argv


def env_list(name: str, default: str = "") -> list[str]:
  raw = os.environ.get(name, default)
  return [item.strip() for item in raw.split(",") if item.strip()]


def env_bool(name: str, default: bool = False) -> bool:
  value = os.environ.get(name)
  if value is None:
    return default
  return value.lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get(
  "DJANGO_SECRET_KEY", "dev-only-insecure-key-tarifa-tarifa"
)
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")

INSTALLED_APPS = [
  "corsheaders",
  "django.contrib.contenttypes",
  "django.contrib.auth",
  "rest_framework",
  "quotes",
  "accounts",
]

MIDDLEWARE = [
  "django.middleware.security.SecurityMiddleware",
  "django.middleware.clickjacking.XFrameOptionsMiddleware",
  "corsheaders.middleware.CorsMiddleware",
  "django.middleware.common.CommonMiddleware",
  "django.middleware.csrf.CsrfViewMiddleware",
]

ROOT_URLCONF = "tarifa.urls"
WSGI_APPLICATION = "tarifa.wsgi.application"
ASGI_APPLICATION = "tarifa.asgi.application"

TEMPLATES: list[dict[str, object]] = []

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if TESTING:
  # Las pruebas nunca tocan la base real (aunque .env apunte a Supabase).
  DATABASES = {
    "default": {
      "ENGINE": "django.db.backends.sqlite3",
      "NAME": "file:memorydb_default?mode=memory&cache=shared",
    }
  }
elif DATABASE_URL:
  DATABASES = {
    "default": dj_database_url.config(
      default=DATABASE_URL,
      conn_max_age=600,
      ssl_require=env_bool("DATABASE_SSL_REQUIRE", not DEBUG),
    )
  }
else:
  DATABASES = {
    "default": {
      "ENGINE": "django.db.backends.sqlite3",
      "NAME": BASE_DIR / "db.sqlite3",
    }
  }

LANGUAGE_CODE = "es-mx"
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
APPEND_SLASH = False
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# URL pública del frontend (para enlaces de reset de contraseña, etc.).
PUBLIC_SITE_URL = os.environ.get("PUBLIC_SITE_URL", "").rstrip("/")

# CORS: local por defecto y cualquier sitio de Netlify (incluye previews).
CORS_ALLOWED_ORIGINS = env_list(
  "CORS_ALLOWED_ORIGINS",
  "http://localhost:4321,http://127.0.0.1:4321,"
  "http://localhost:5173,http://127.0.0.1:5173",
)
CORS_ALLOWED_ORIGIN_REGEXES = env_list(
  "CORS_ALLOWED_ORIGIN_REGEXES",
  r"^http://localhost:\d+$,^http://127\.0\.0\.1:\d+$,^https://.*\.netlify\.app$",
)
CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", False)
CORS_ALLOW_HEADERS = [*default_headers, "x-contact-token", "x-insights-token"]

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
if not DEBUG:
  SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
  # El health check de Render llega por HTTP interno; lo dejamos exento para
  # que la plataforma no marque el servicio como caído.
  SECURE_REDIRECT_EXEMPT = [r"^api/health/?$"]
  SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "31536000"))
  SECURE_HSTS_INCLUDE_SUBDOMAINS = False
  SECURE_HSTS_PRELOAD = False
  SESSION_COOKIE_SECURE = True
  CSRF_COOKIE_SECURE = True
  SECURE_CONTENT_TYPE_NOSNIFF = True
  SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
  X_FRAME_OPTIONS = "DENY"


def client_ip(request) -> str:
  """IP real detrás del proxy de Render (X-Forwarded-For)."""
  forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
  first = forwarded.split(",")[0].strip()
  return first or request.META.get("REMOTE_ADDR", "")

# Cache configuration for rate limiting
REDIS_URL = os.environ.get("REDIS_URL", "").strip()
if REDIS_URL:
  CACHES = {
    "default": {
      "BACKEND": "django.core.cache.backends.redis.RedisCache",
      "LOCATION": REDIS_URL,
    }
  }
else:
  CACHES = {
    "default": {
      "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
      "LOCATION": "tarifa",
    }
  }

# Analítica anónima de cotizaciones. Se apaga con QUOTE_ANALYTICS_ENABLED=false.
QUOTE_ANALYTICS_ENABLED = env_bool("QUOTE_ANALYTICS_ENABLED", True)

# Revisión legal orientativa en el PDF. Necesita un proveedor de búsqueda
# (Tavily o Brave). Sin clave, la sección simplemente no aparece.
LEGAL_REVIEW_ENABLED = env_bool("LEGAL_REVIEW_ENABLED", True)
LEGAL_SEARCH_PROVIDER = os.environ.get("LEGAL_SEARCH_PROVIDER", "")
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")
BRAVE_SEARCH_API_KEY = os.environ.get("BRAVE_SEARCH_API_KEY", "")
LEGAL_LLM_API_KEY = os.environ.get("LEGAL_LLM_API_KEY", "")
LEGAL_LLM_BASE_URL = os.environ.get("LEGAL_LLM_BASE_URL", "")
LEGAL_LLM_MODEL = os.environ.get("LEGAL_LLM_MODEL", "")
LEGAL_RATE_LIMIT_PER_MINUTE = int(
  os.environ.get("LEGAL_RATE_LIMIT_PER_MINUTE", "6")
)
LEGAL_RATE_LIMIT_PER_DAY = int(os.environ.get("LEGAL_RATE_LIMIT_PER_DAY", "40"))
LEGAL_REVIEW_CACHE_SECONDS = int(
  os.environ.get("LEGAL_REVIEW_CACHE_SECONDS", str(60 * 60 * 12))
)

# Versión del consentimiento de investigación. Súbela cuando cambie el texto.
RESEARCH_CONSENT_VERSION = os.environ.get("RESEARCH_CONSENT_VERSION", "2026-12")

# Token del panel interno de datos. Sin token, /api/insights/overview responde 503.
INSIGHTS_TOKEN = os.environ.get("INSIGHTS_TOKEN", "")

# Rate limiting (habilitado por defecto en producción; puede apagarse por env).
RATELIMIT_ENABLE = env_bool("RATELIMIT_ENABLE", not DEBUG) and not TESTING
RATELIMIT_USE_CACHE = "default"
# Render está detrás de un proxy: sin esto todos los usuarios compartirían la
# misma IP y un solo atacante podría bloquear a todos.
RATELIMIT_IP_META_KEY = client_ip

# DRF settings
REST_FRAMEWORK = {
  "DEFAULT_RENDERER_CLASSES": [
    "rest_framework.renderers.JSONRenderer",
  ],
  "DEFAULT_PARSER_CLASSES": [
    "rest_framework.parsers.JSONParser",
    "rest_framework.parsers.FormParser",
    "rest_framework.parsers.MultiPartParser",
  ],
  "EXCEPTION_HANDLER": "rest_framework.views.exception_handler",
}

# Mercado Pago
MERCADO_PAGO_WEBHOOK_SECRET = os.environ.get("MERCADO_PAGO_WEBHOOK_SECRET", "")
MP_ACCESS_TOKEN = os.environ.get("MP_ACCESS_TOKEN", "")  # plataforma (recibe comisión/suscripciones)
MP_PUBLIC_KEY = os.environ.get("MP_PUBLIC_KEY", "")
MP_CLIENT_ID = os.environ.get("MP_CLIENT_ID", "")
MP_CLIENT_SECRET = os.environ.get("MP_CLIENT_SECRET", "")
MP_REDIRECT_URI = os.environ.get("MP_REDIRECT_URI", "")
# URL pública del backend. Render la expone como RENDER_EXTERNAL_URL.
BACKEND_PUBLIC_URL = (
  os.environ.get("BACKEND_PUBLIC_URL", "")
  or os.environ.get("RENDER_EXTERNAL_URL", "")
).rstrip("/")
MP_WEBHOOK_URL = os.environ.get("MP_WEBHOOK_URL", "") or (
  f"{BACKEND_PUBLIC_URL}/api/webhooks/mercadopago" if BACKEND_PUBLIC_URL else ""
)
# Comisión por cobro eliminada (modelo anterior). Se conserva la variable por compatibilidad.
PLATFORM_FEE_PERCENT = float(os.environ.get("PLATFORM_FEE_PERCENT", "0"))
PREMIUM_PLAN_PRICE_MXN = int(os.environ.get("PREMIUM_PLAN_PRICE_MXN", "69"))
PLAN_PASS_PRICE_MXN = int(os.environ.get("PLAN_PASS_PRICE_MXN", "25"))
PLAN_PASS_DURATION_HOURS = int(os.environ.get("PLAN_PASS_DURATION_HOURS", "24"))

# Email settings (reset de contraseña y avisos de contacto).
# Resend se usa por su API HTTPS (Render bloquea SMTP tradicional en varios
# planes). El backend SMTP sigue disponible si se configura explícitamente.
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
RESEND_API_URL = os.environ.get(
  "RESEND_API_URL", "https://api.resend.com/emails"
).strip()
EMAIL_BACKEND = os.environ.get(
  "EMAIL_BACKEND",
  (
    "tarifa.email_backend.ResendEmailBackend"
    if RESEND_API_KEY
    else "django.core.mail.backends.console.EmailBackend"
  ),
)
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "15"))
DEFAULT_FROM_EMAIL = os.environ.get(
  "DEFAULT_FROM_EMAIL",
  (
    "Tarifapp <onboarding@resend.dev>"
    if RESEND_API_KEY
    else "Tarifapp <noreply@tarifapp.app>"
  ),
)
# Buzón que recibe los mensajes del formulario de contacto. Si no se define,
# se usa la misma dirección de salida.
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", DEFAULT_FROM_EMAIL).strip()
# El backend de consola no entrega correos reales: úsalo solo en desarrollo.
_EMAIL_BACKEND_PLACEHOLDER = any(
  marker in EMAIL_BACKEND.lower()
  for marker in ("console", "locmem", "dummy", "filebased")
)
_USES_RESEND_BACKEND = "resend" in EMAIL_BACKEND.lower()
EMAIL_DELIVERY_CONFIGURED = (not _EMAIL_BACKEND_PLACEHOLDER) and (
  (_USES_RESEND_BACKEND and bool(RESEND_API_KEY))
  or (not _USES_RESEND_BACKEND and bool(EMAIL_HOST))
)
# El correo promete un enlace válido por 24 horas.
PASSWORD_RESET_TIMEOUT = int(os.environ.get("PASSWORD_RESET_TIMEOUT", "86400"))
