"""Production settings. Every secret is required from the environment; the process fails fast without it."""

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import (
    MIDDLEWARE,
    env,
    env_list,
    parse_csrf_trusted_origins,
    parse_trusted_proxy_count,
    secure_proxy_ssl_header,
)

DEBUG = False

# Plaintext HTTP is rejected before anything else runs (NFR-SEC-5, AT-SEC-01). Because the rejection comes
# first, SECURE_SSL_REDIRECT below can never actually redirect; it is set so deployment checks reflect intent.
MIDDLEWARE = ["apps.core.middleware.RejectInsecureRequestMiddleware", *MIDDLEWARE]
SECURE_SSL_REDIRECT = True

# The proxy topology must be stated, not assumed (OD-22): per-address rate limits and the audit source address
# depend on it. 0 = no proxy in front (REMOTE_ADDR); N = N trusted proxies append to X-Forwarded-For.
TRUSTED_PROXY_COUNT = parse_trusted_proxy_count(env("TF_TRUSTED_PROXY_COUNT"))
# TLS terminates at the platform load balancer (ARCHITECTURE §14). SD-96: X-Forwarded-Proto is trusted only
# when a trusted proxy is stated; that proxy must OVERWRITE the header and the app must be reachable only
# through it.
SECURE_PROXY_SSL_HEADER = secure_proxy_ssl_header(TRUSTED_PROXY_COUNT)
# The rate-limit store is mandatory in production (SD-42): fail at startup, not at the first login.
# base.py has already built the Redis entry from the same variable.
CACHE_URL = env("TF_CACHE_URL")
# Credential hashing key and the setup-link page are mandatory in production (Phase 2 Task 6).
CREDENTIAL_HMAC_KEY = env("TF_CREDENTIAL_HMAC_KEY")
SETUP_LINK_BASE_URL = env("TF_SETUP_LINK_BASE_URL")
# Private uploads must be placed deliberately in production (outside the web root; OD-03), never by default.
PRIVATE_MEDIA_ROOT = env("TF_PRIVATE_MEDIA_ROOT")

# Email over SMTP; the provider and sender domain are open (OD-02), so the values are optional until Phase 7.
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("TF_EMAIL_HOST", "")
EMAIL_PORT = int(env("TF_EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("TF_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("TF_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 10

# Payments (4.5, OD-01): the fake gateway is never allowed in production, and no live adapter exists yet,
# so the
# provider defaults to `none` (initiation answers 503, every webhook fails verification). `payments.E001`
# checks
# the same again at deploy time.
PAYMENT_PROVIDER = env("TF_PAYMENT_PROVIDER", "none")
if PAYMENT_PROVIDER == "fake":
    raise ImproperlyConfigured("TF_PAYMENT_PROVIDER must not be 'fake' in production (OD-01).")

# The public site may be served from another host that forwards /api here. Django then sees a browser Origin
# that is not this host and refuses every write with 403 unless that origin is listed. Empty = same host only.
CSRF_TRUSTED_ORIGINS = parse_csrf_trusted_origins(env_list("TF_CSRF_TRUSTED_ORIGINS"))
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# SECURE_HSTS_PRELOAD is deliberately left False: preloading commits the whole domain to HTTPS-only in
# browsers and cannot be undone quickly. It waits for the domain decision (OD-04).
