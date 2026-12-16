"""Django settings for FuelRoute.

Environment variables (see ``.env.example``): ``SECRET_KEY``, ``DEBUG``, ``ALLOWED_HOSTS``,
Postgres credentials, ``GEOAPIFY_API_KEY``. The routing API key is server-only; it is never
exposed to the React build.

``ROUTING`` holds corridor bounds, per-trip HTTP attempt budget (3), provider timeouts,
and cache/TTL knobs including shared-plan TTL (1800 s). ``CACHES`` uses PostgreSQL
``DatabaseCache`` (``createcachetable`` in Docker entrypoint) for Geoapify responses and
opaque trip-share payloads.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


SECRET_KEY = env("SECRET_KEY", "django-insecure-dev-only")
DEBUG = env("DEBUG", "0") == "1"
_allow = env("ALLOWED_HOSTS", "localhost,127.0.0.1")
ALLOWED_HOSTS = [h.strip() for h in _allow.split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    "rest_framework",
    "drf_spectacular",
    "stations",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": env("POSTGRES_DB", "fuelroute"),
        "USER": env("POSTGRES_USER", "fuelroute"),
        "PASSWORD": env("POSTGRES_PASSWORD", "fuelroute"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
    }
}

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "routing.exceptions.routing_exception_handler",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "FuelRoute API",
    "DESCRIPTION": "US truck route fuel stop optimization (assessment).",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "fuelroute_cache",
        "OPTIONS": {"MAX_ENTRIES": 500},
    }
}

GEOAPIFY_API_KEY = env("GEOAPIFY_API_KEY")

ROUTING = {
    "PROVIDER_MODE": "truck",
    "CORRIDOR_DEFAULT_M": 1609.344,
    "CORRIDOR_MIN_M": 100.0,
    "CORRIDOR_MAX_M": 8046.72,
    "MAX_HTTP_ATTEMPTS": 3,
    "TRIP_DEADLINE_S": 25.0,
    "CONNECT_TIMEOUT_S": 3.0,
    "GEOCODE_TIMEOUT_S": 6.0,
    "ROUTE_TIMEOUT_S": 15.0,
    "ROUTE_CACHE_TTL_S": 24 * 3600,
    "GEOCODE_CACHE_TTL_S": 7 * 24 * 3600,
    # Opaque /plan/<id> links. Database cache only — not a trip table.
    "TRIP_SHARE_TTL_S": 30 * 60,
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
        "routing": {"handlers": ["console"], "level": "INFO"},
    },
}