"""Settings shared by every environment.

Requirement references are to docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md (v1.4). Nothing here is hardcoded
business configuration (FR-CFG-1); secrets and deployment values come from the environment (NFR-SEC-4).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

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
    "apps.ledger",
    "apps.redemption",
    "apps.events",
    "apps.registrations",
    "apps.attendance",  # 4.6e: check-in and attendance
    "apps.predictions",
    "apps.results",  # 4.6f: results, finalisation, settlement (after predictions: resolves their stakes)
    "apps.content",
    "apps.access",
    "apps.notifications",
    "apps.accommodation",
    "apps.idempotency",  # 4.5 PY-13 (TB-17): the general Idempotency-Key record
    "apps.payments",  # 4.5: the payments core
    "apps.topups",  # 4.11a: coin top-ups (a payable on the 4.5 seam)
    "apps.analytics",  # 4.14a1: the Admin analytics dashboard (read-only, no model)
    "apps.files",  # 4.8b (TB-11): private stored files
    "apps.sidequest",  # 4.8a: SideQuest lab operations
    "apps.challenges",  # 4.9: daily challenge pools and assignments
    "apps.reconciliation",  # 4.14b1: reconciliation, close-out and exports
    "apps.privacy",  # 4.15b: personal-data export and purge
]
# django.contrib.admin is deliberately not installed (Phase 1 assumption A5): §16.2 Account defines no
# is_staff / is_superuser fields, and the Admin Portal is the only administrative UI (FR-SYS-2).
# django.contrib.sessions is not needed: the account-bound engine brings its own model (Phase 2 Task 3).

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # 4.2a M-2: above SessionMiddleware, so it sees the final response (a flushed idle session, a re-minted
    # CSRF token) and keeps any cookie-setting response out of shared caches.
    "apps.core.middleware.PrivateCookieResponseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",  # Phase 2 Task 3: server-side sessions
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",  # NFR-SEC-7
    "django.contrib.auth.middleware.AuthenticationMiddleware",  # the account, read fresh on every request
    "apps.accounts.middleware.SessionActivityMiddleware",  # inactivity expiry per session kind (NFR-SEC-2/3)
    "apps.accounts.middleware.SecurityStateGateMiddleware",  # the single gate (FR-RBAC-14o; OD-12)
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database: one primary PostgreSQL database (FR-SYS-3), two roles (FR-DATA-6/16, TB-50) ---------------
DB_OWNER_ROLE = env("TF_DB_OWNER_USER", "techfiesta_owner")
DB_RUNTIME_ROLE = env("TF_DB_APP_USER", "techfiesta_app")
DB_CONNECT_AS = env("TF_DB_ROLE", "runtime")


# TD-22 (4.4a plan section 6, LG-15): per-connection limits for the runtime role only.
# - lock_timeout 15 s covers one stalled SMTP operation (EMAIL_TIMEOUT, SD-86).
# - statement_timeout 30 s sits above it, so a lock wait is reported as 55P03 rather than 57014.
# - idle_in_transaction_session_timeout 180 s exceeds the worst SMTP send made while an account lock is held
#   (about 10 operations x EMAIL_TIMEOUT, plus margin) and the 4.15a file step.
# The owner role (migrations, tests) sets none.
DB_RUNTIME_TIMEOUTS = {
    "lock_timeout": "15s",
    "statement_timeout": "30s",
    "idle_in_transaction_session_timeout": "180s",
}


def database_settings(connect_as: str) -> dict:
    """Connection settings for the runtime role (default) or the migration-owner role."""
    if connect_as not in ("runtime", "owner"):
        raise ImproperlyConfigured("TF_DB_ROLE must be 'runtime' or 'owner'.")
    prefix = "TF_DB_APP" if connect_as == "runtime" else "TF_DB_OWNER"
    options = {}
    if connect_as == "runtime":  # libpq `options`: applied to every connection the application opens
        options = {"options": " ".join(f"-c {name}={value}" for name, value in DB_RUNTIME_TIMEOUTS.items())}
    databases = {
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
    if options:
        databases["default"]["OPTIONS"] = options
    return databases


def parse_trusted_proxy_count(raw: str) -> int:
    """The number of trusted reverse proxies in front of the app: a non-negative integer (0 = none)."""
    value = raw.strip()
    if not (value.isascii() and value.isdigit()):
        raise ImproperlyConfigured("TF_TRUSTED_PROXY_COUNT must be a non-negative integer (0 = no proxy).")
    return int(value)


def secure_proxy_ssl_header(count: int) -> tuple[str, str] | None:
    """Trust X-Forwarded-Proto only when at least one trusted proxy is stated (SD-96, NFR-SEC-5).

    With no proxy the header is client-controlled, so honouring it would let plain HTTP pose as HTTPS. With a
    proxy, the proxy must OVERWRITE the header and the app must be reachable only through it.
    """
    return ("HTTP_X_FORWARDED_PROTO", "https") if count >= 1 else None


def parse_csrf_trusted_origins(origins: list[str]) -> list[str]:
    """Browser origins, besides the API host, that may send state-changing requests (NFR-SEC-7).

    Each entry is exactly `https://host[:port]`. Wildcards are refused: `https://*.vercel.app` would trust
    every site hosted there.
    """
    for origin in origins:
        try:
            parts = urlsplit(origin)
            valid = parts.scheme == "https" and bool(parts.hostname) and "*" not in origin
            valid = valid and "@" not in origin and parts.port != 0 and origin == f"https://{parts.netloc}"
        except ValueError:
            valid = False
        if not valid:
            raise ImproperlyConfigured(
                "TF_CSRF_TRUSTED_ORIGINS must be a comma list of https://host[:port] origins, "
                "without paths or wildcards."
            )
    return origins


# --- Client address behind proxies (FR-RBAC-15, NFR-SEC-8, FR-AUD-2; OD-22) -------------------------------
# How many trusted proxies append to X-Forwarded-For. 0 (default here) uses REMOTE_ADDR only; prod.py requires
# the value to be stated explicitly. See apps.audit.service.client_address.
TRUSTED_PROXY_COUNT = parse_trusted_proxy_count(env("TF_TRUSTED_PROXY_COUNT", "0"))

DATABASES = database_settings(DB_CONNECT_AS)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Identity ------------------------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.Account"  # must exist before the first migration (SRS_ANALYSIS §7 item 1)
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",  # NFR-SEC-1: purpose-built, salted, work factor
]

# --- Credentials (FR-DATA-25, FR-DATA-29; TB-47; Phase 2 Task 6) ----------------------------------------
# OTPs, setup tokens, reset tokens and temporary passwords are stored only as HMAC-SHA256 under this key, so a
# database read reveals no live credential. Required in production (prod.py); unset elsewhere, issuing or
# checking a credential fails (closed) rather than run with a weak or default key (NFR-SEC-4).
CREDENTIAL_HMAC_KEY = env("TF_CREDENTIAL_HMAC_KEY", "")
# Where a staff setup link points (the Admin Portal's password-setup page; its origin is decided with OD-04).
SETUP_LINK_BASE_URL = env("TF_SETUP_LINK_BASE_URL", "http://127.0.0.1:5173/setup-password")

# --- Private uploads (FR-SEC-1, FR-DATA-23; OD-03 decides production storage; Phase 2 Task 8) --------------
# ID documents are stored outside any web root under system-generated names and are never URL-served: they
# leave only through the Admin download endpoint, as attachments. `var/` is git-ignored.
PRIVATE_MEDIA_ROOT = env("TF_PRIVATE_MEDIA_ROOT", str(BASE_DIR / "var" / "private-media"))

# --- Audit export (FR-AUD-4; Task 13, C-14) ---------------------------------------------------------------
# The CSV export is built in memory, so it refuses a request that matches more rows than this (400, no audit
# row); the Admin narrows the date range and exports in chunks. Revisit streaming before Phase 4.4 volumes.
AUDIT_EXPORT_MAX_ROWS = int(env("TF_AUDIT_EXPORT_MAX_ROWS", "50000"))

# --- Sessions (NFR-SEC-2, NFR-SEC-2a, NFR-SEC-3; TB-10, TB-51; SD-16, SD-23, SD-24) ----------------------
# Server-side, account-bound database sessions. Expiry slides from the account kind's inactivity timeout in
# PlatformSettings (SD-23); the browser cookie keeps Django's default lifetime, and the server row decides.
SESSION_ENGINE = "apps.accounts.session_store"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"  # production value depends on OD-04
# The CSRF token lives in its own cookie, so it never needs a stored session (SD-24).
CSRF_USE_SESSIONS = False

# --- Personal-data purge (4.15b, NFR-PRIV-3) ------------------------------------------------------------
# The kill switch of the irreversible purge. OFF unless the deployment environment says exactly "true";
# turning it on is an owner action. While it is off, no export is created or downloaded and no purge starts,
# resumes or runs a batch (the preview stays available).
PRIVACY_PURGE_ENABLED = env("TF_PRIVACY_PURGE_ENABLED", "false") == "true"

# --- Time (FR-API-8, FR-DATA-20) -------------------------------------------------------------------------
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# --- API conventions (FR-API-1) --------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    # The account-bound session, with CSRF on every unsafe request, anonymous included (Phase 2 Task 3;
    # NFR-SEC-7, I-3). Every view is closed unless it opts out (FR-RBAC-3, FR-API-3).
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.CsrfEnforcingSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # Every error leaves as {"ok": false, "message", "code", "errors"} (FR-API-4, FR-API-5).
    "EXCEPTION_HANDLER": "apps.core.exception_handler.handle_exception",
    # Lists carry a stable total count (FR-API-7).
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.EnvelopePageNumberPagination",
    "PAGE_SIZE": 50,
}

# CSRF failures keep the JSON envelope (NFR-SEC-7, FR-API-5).
CSRF_FAILURE_VIEW = "apps.core.views.csrf_failure"

# --- Cache: the rate-limit and OTP-lockout store (Phase 2 Task 4; SD-39, SD-40, SD-42) --------------------
# Redis database 1 (Celery uses database 0). Production requires TF_CACHE_URL (prod.py). Unset elsewhere, the
# store refuses every operation, so rate-limited endpoints fail closed with 503 rather than fall back to a
# per-process memory cache (SD-40). Short socket timeouts make an outage fail fast.
CACHE_URL = env("TF_CACHE_URL", "")
CACHES = {
    "default": (
        {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": CACHE_URL,
            "KEY_PREFIX": "tf",
            "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2},
        }
        if CACHE_URL
        else {"BACKEND": "apps.core.cache.UnavailableCache"}
    )
}

# --- Celery (A-78, NFR-SYS-1) -----------------------------------------------------------------------------
CELERY_BROKER_URL = env("TF_REDIS_URL")
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_IGNORE_RESULT = True
# Owner decision of 17 December 2026, 17:15: the official student email domain (exact match, no
# subdomains). NMIMS sign-up and email change, and new or promoted Admin accounts, require it.
NMIMS_EMAIL_DOMAIN = env("TF_NMIMS_EMAIL_DOMAIN", "nmims.in")
# N-5 (owner decision of 17 December 2026): a signup never verified is expired after this many days.
PENDING_SIGNUP_EXPIRY_DAYS = 7
# Scheduled jobs (TB-68: local Compose "beat" service; production scheduling is decided in Phase 7).
CELERY_BEAT_SCHEDULE = {
    "retry-pending-emails": {"task": "notifications.retry_pending_emails", "schedule": 60.0},
    "purge-expired-sessions": {"task": "accounts.purge_expired_sessions", "schedule": 3600.0},
    "record-expired-grants": {"task": "access.record_expired_grants", "schedule": 60.0},  # Task 11, C-7
    # 4.15a (NFR-PRIV-3): hourly; the jobs act one day before the 30 and 90 day maxima (RT-3)
    "retention-pending-changes": {"task": "accounts.delete_due_pending_changes", "schedule": 3600.0},
    "retention-id-documents": {"task": "accounts.delete_due_id_documents", "schedule": 3600.0},
    "expire-unverified-signups": {"task": "accounts.expire_unverified_signups", "schedule": 3600.0},  # N-5
    # 4.4a LG-18 (FR-LDG-19): release the redemption holds whose expiry has passed; never waits (SKIP LOCKED)
    "accommodation-expire-holds": {"task": "accommodation.expire_holds", "schedule": 60.0},  # 4.13a
    "accommodation-purge-welfare": {"task": "accommodation.purge_welfare", "schedule": 3600.0},  # ED-33
    "release-expired-holds": {"task": "ledger.release_expired_holds", "schedule": 60.0},
    "run-coin-expiry": {"task": "ledger.run_coin_expiry", "schedule": 60.0},
    # 4.6a1 CK-14 (FR-REG-5c, 13): expire the unpaid orders whose hold has lapsed; never waits (SKIP LOCKED)
    "expire-registration-orders": {"task": "registrations.expire_orders", "schedule": 60.0},
    # 4.6c1 TM-18: finish held confirmations (a reinstated recipient, a late member) and bind held team slots
    "reevaluate-held-registrations": {"task": "registrations.reevaluate_held", "schedule": 60.0},
    # 4.6d1 RL-4 (ED-10): end the registrations and unpaid orders of a cancelled event; never waits
    "cancel-event-registrations": {"task": "registrations.cancel_event_registrations", "schedule": 60.0},
    # 4.6d2 RL-11: lock due team rosters, purge held keys, void incomplete teams; never waits
    "roster-lock-teams": {"task": "registrations.roster_lock", "schedule": 60.0},
    # 4.5 (FR-PAY-11, review M-4): expire payments past their deadline, and decide verified receipts left in
    # RECEIVED; both never wait (SKIP LOCKED)
    "expire-due-payments": {"task": "payments.expire_due", "schedule": 60.0},
    "reprocess-received-payments": {"task": "payments.reprocess_received", "schedule": 60.0},
    # 4.10 PR-20 (FR-PRD-5, FR-PRD-15): close the markets whose time has passed; resume any unapplied
    # settlement or void. Neither touches a hold except through a declared resolution (AT-PRD-16).
    # 4.11a (TU-16, FR-PAY-11): close the top-ups past their window, and those left open after the coin expiry
    "expire-due-topups": {"task": "topups.expire_due", "schedule": 60.0},
    "close-due-markets": {"task": "predictions.close_due_markets", "schedule": 60.0},
    "apply-prediction-resolutions": {"task": "predictions.apply_resolutions", "schedule": 60.0},
    # 4.7b1 AN-8, AN-9 (FR-CNT-8, FR-CNT-11): start the email dispatch of each live, email-marked announcement
    # and queue its recipients in batches; never waits (SKIP LOCKED)
    "announcements-fan-out": {"task": "content.announcements_fan_out", "schedule": 60.0},
    # 4.14b1 RC-2: fail a gateway reconciliation run that stopped (RUNNING or QUEUED for 15 minutes)
    "reconciliation-fail-stale-runs": {"task": "reconciliation.fail_stale_runs", "schedule": 300.0},
    # 4.15b PG-9: delete personal-data exports 30 days old
    "privacy-delete-expired-exports": {"task": "privacy.delete_expired_exports", "schedule": 3600.0},
    # 4.15b PG-23 / PG-15: begin runs after the 24-hour wait; re-queue a run whose worker stopped
    "privacy-begin-due-purges": {"task": "privacy.begin_due_purges", "schedule": 300.0},
    "privacy-resume-stalled-purges": {"task": "privacy.resume_stalled_purges", "schedule": 300.0},
    # 4.8c C.5: remove unreferenced evidence files older than 24 h; never waits (SKIP LOCKED)
    "sidequest-cleanup-orphan-evidence": {"task": "sidequest.cleanup_orphan_evidence", "schedule": 3600.0},
    # 4.8d LB-07: settle due SideQuest festival days when free of blockers; skips busy/blocked days
    "sidequest-settle-due-days": {"task": "sidequest.settle_due_days", "schedule": 300.0},
    # 4.9b (FR-CHL-11, 23): assign from pending triggers; expire, fail and remind; never waits
    "challenges-process-triggers": {"task": "challenges.process_triggers", "schedule": 60.0},
    "challenges-sweep-deadlines": {"task": "challenges.sweep_deadlines", "schedule": 60.0},
    "challenges-process-conditions": {"task": "challenges.process_conditions", "schedule": 60.0},
    "challenges-cleanup-orphan-evidence": {"task": "challenges.cleanup_orphan_evidence", "schedule": 3600.0},
}

# 4.14b1 B.4 RC-6: the most rows any reconciliation export may hold; one more is refused (400 TOO_MANY_ROWS).
RECONCILIATION_EXPORT_MAX_ROWS = 100_000  # a code setting, not an environment value (B.4)

# --- Payments (4.5; FR-PAY-4 to FR-PAY-6; OD-01: the fake gateway only, no live key anywhere) ---------------
# `fake` is the only adapter built, and it may be selected only when DEBUG is true or the test settings
# allow it
# (`PAYMENT_FAKE_ALLOWED`): anywhere else it is a system check ERROR at startup (`payments.E001`), `prod.py`
# refuses it, and the adapter registry will not hand it out. The default is `none` (no adapter): initiation
# answers 503 and every webhook fails verification (fail closed; no simulated success in production code).
# Webhook secrets are comma-separated (two at most are used, for rotation), each at least 32 characters;
# they and
# the publishable key id come only from the environment (NFR-SEC-4), and `RedactSecretsFilter` masks any
# `...SECRET...` pair in a log line.
PAYMENT_PROVIDER = env("TF_PAYMENT_PROVIDER", "none")
PAYMENT_WEBHOOK_SECRETS = env_list("TF_PAYMENT_WEBHOOK_SECRETS")
PAYMENT_KEY_ID = env("TF_PAYMENT_KEY_ID", "fake_key_id")  # publishable: it reaches the client
PAYMENT_FAKE_ALLOWED = False  # the test settings only (dev has DEBUG); never in production
PAYMENT_FAKE_STORE = "memory"  # the fake gateway's state: "memory" (tests) or "cache" (the development walk)

# --- Email: the only outbound channel (FR-CNT-12) ---------------------------------------------------------
# Development prints email to the console (the worker's log); tests use Django's in-memory outbox. The
# production provider is open (OD-02): prod.py reads SMTP settings from the environment.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
# Bounds the SMTP wait while the worker holds an account row lock (SD-64(1) extension); prod sets the same.
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env("TF_EMAIL_FROM", "Techfiesta '26 <no-reply@techfiesta.invalid>")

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
    # Django's own loggers would otherwise keep their default handlers (unfiltered console and mail_admins in
    # DEFAULT_LOGGING), which print tracebacks without redaction (B-02). Only the filtered handler.
    "loggers": {"django": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}
# Do not let the Celery worker strip the root logger's handlers: that would drop the redaction filter (B-02).
CELERY_WORKER_HIJACK_ROOT_LOGGER = False
