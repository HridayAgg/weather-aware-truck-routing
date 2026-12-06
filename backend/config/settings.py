"""Django settings. Everything deployment-specific comes from environment variables."""
import os
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / ".cache"


def _env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-insecure-key-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "0").lower() in {"1", "true", "yes"}
ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS", "*")  # wide open for the demo
CSRF_TRUSTED_ORIGINS = _env_list("CSRF_TRUSTED_ORIGINS")

# Behind a TLS-terminating reverse proxy (Tailscale Funnel, Render): trust its forwarded scheme header.
if os.environ.get("DJANGO_BEHIND_PROXY", "0").lower() in {"1", "true", "yes"}:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Sub-path the whole app is mounted under, e.g. "/haulsafe" (empty = served at the root).
URL_PREFIX = ("/" + os.environ.get("URL_PREFIX", "").strip("/")).rstrip("/")

# Built single-page app. When the directory exists WhiteNoise serves it from "/".
FRONTEND_DIST = Path(os.environ.get("FRONTEND_DIST", BASE_DIR.parent / "frontend" / "dist"))

INSTALLED_APPS = [
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# No models are used; SQLite exists only because Django expects a default database.
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": CACHE_DIR / "db.sqlite3"}}

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": str(CACHE_DIR / "django"),
        "OPTIONS": {"MAX_ENTRIES": 5000},
    }
}

# WhiteNoise serves the SPA's hashed bundles (FRONTEND_DIST/assets) at <prefix>/assets/. index.html and
# client-side routes are answered by the spa_index view, so everything lives under URL_PREFIX.
STATIC_URL = f"{URL_PREFIX}/assets/"
if (FRONTEND_DIST / "assets").is_dir():
    STATIC_ROOT = FRONTEND_DIST / "assets"
# Vite names bundles <name>-<8 char hash>.<ext>: safe to cache forever.
WHITENOISE_IMMUTABLE_FILE_TEST = lambda path, url: bool(re.search(r"-[A-Za-z0-9_-]{8}\.\w+$", url))  # noqa: E731

USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    # Stateless JSON API: no session auth, therefore no CSRF checks.
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "routing.api.errors.handle_exception",
    # Light per-IP limits protect the free upstream services.
    # Number of trusted proxies in front of the app, so throttles key on the client IP from X-Forwarded-For.
    "NUM_PROXIES": int(os.environ["DRF_NUM_PROXIES"]) if os.environ.get("DRF_NUM_PROXIES") else None,
    "DEFAULT_THROTTLE_RATES": {"heavy": "30/min", "geocode": "120/min"},
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "loggers": {"routing": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}
