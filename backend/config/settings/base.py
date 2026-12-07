"""Settings shared by every environment.

Requirement references are to docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md (v1.4). Nothing here is hardcoded
business configuration (FR-CFG-1); secrets and deployment values come from the environment (NFR-SEC-4).
"""

from __future__ import annotations

from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.env import env, env_list

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # backend/

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "rest_framework",
    "apps.core",
    "apps.accounts",
    "apps.audit",
    "apps.festival",
    "apps.access",
    "apps.notifications",
]
# django.contrib.admin is deliberately not installed (Phase 1 assumption A5): §16.2 Account defines no
# is_staff / is_superuser fields, and the Admin Portal is the only administrative UI (FR-SYS-2).
# Sessions are added in Phase 2 with the account-linked session store (docs/design/SECURITY_ARCHITECTURE.md).

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",  # NFR-SEC-7
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database: one primary PostgreSQL database (FR-SYS-3), two roles (FR-DATA-6/16, TB-50) ---------------
DB_OWNER_ROLE = env("TF_DB_OWNER_USER", "techfiesta_owner")
DB_RUNTIME_ROLE = env("TF_DB_APP_USER", "techfiesta_app")
DB_CONNECT_AS = env("TF_DB_ROLE", "runtime")


def database_settings(connect_as: str) -> dict:
    """Connection settings for the runtime role (default) or the migration-owner role."""
    if connect_as not in ("runtime", "owner"):
        raise ImproperlyConfigured("TF_DB_ROLE must be 'runtime' or 'owner'.")
    prefix = "TF_DB_APP" if connect_as == "runtime" else "TF_DB_OWNER"
    return {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": env("TF_DB_HOST"),
            "PORT": env("TF_DB_PORT"),
            "NAME": env("TF_DB_NAME"),
            "USER": env(f"{prefix}_USER"),
            "PASSWORD": env(f"{prefix}_PASSWORD"),
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
        }
    }


DATABASES = database_settings(DB_CONNECT_AS)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Identity ------------------------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.Account"  # must exist before the first migration (SRS_ANALYSIS §7 item 1)
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",  # NFR-SEC-1: purpose-built, salted, work factor
]

# --- Time (FR-API-8, FR-DATA-20) -------------------------------------------------------------------------
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# --- API conventions (FR-API-1) --------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    # No authentication until the Phase 2 session store exists; every non-public view is therefore closed
    # (FR-RBAC-3, FR-API-3).
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # Every error leaves as {"ok": false, "message", "code", "errors"} (FR-API-4, FR-API-5).
    "EXCEPTION_HANDLER": "apps.core.exception_handler.handle_exception",
    # Lists carry a stable total count (FR-API-7).
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.EnvelopePageNumberPagination",
    "PAGE_SIZE": 50,
}

# CSRF failures keep the JSON envelope (NFR-SEC-7, FR-API-5).
CSRF_FAILURE_VIEW = "apps.core.views.csrf_failure"

# --- Celery (A-78, NFR-SYS-1) -----------------------------------------------------------------------------
CELERY_BROKER_URL = env("TF_REDIS_URL")
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_IGNORE_RESULT = True

# --- Logging: secrets never reach log output (NFR-SEC-4, FR-RBAC-14h) -------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact_secrets": {"()": "apps.core.logging.RedactSecretsFilter"}},
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "plain",
            "filters": ["redact_secrets"],
        }
    },
    "root": {"handlers": ["console"], "level": "INFO"},
}
