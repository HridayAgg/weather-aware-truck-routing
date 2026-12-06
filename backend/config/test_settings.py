"""Test settings: in-memory cache so tests never touch disk or the network."""
from .settings import *  # noqa: F401,F403

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"heavy": "1000/min", "geocode": "1000/min"}}  # noqa: F405

# Never serve a real frontend build in tests; individual tests point FRONTEND_DIST at a temp dir.
FRONTEND_DIST = BASE_DIR / ".cache" / "no-frontend-build"  # noqa: F405
globals().pop("WHITENOISE_ROOT", None)
globals().pop("WHITENOISE_INDEX_FILE", None)
