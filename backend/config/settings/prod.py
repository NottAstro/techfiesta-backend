"""Production settings. Every secret is required from the environment; the process fails fast without it."""

from .base import *  # noqa: F403
from .base import MIDDLEWARE

DEBUG = False

# Plaintext HTTP is rejected before anything else runs (NFR-SEC-5, AT-SEC-01). Because the rejection comes
# first, SECURE_SSL_REDIRECT below can never actually redirect; it is set so deployment checks reflect intent.
MIDDLEWARE = ["apps.core.middleware.RejectInsecureRequestMiddleware", *MIDDLEWARE]
SECURE_SSL_REDIRECT = True

# TLS terminates at the platform load balancer, which sets X-Forwarded-Proto (ARCHITECTURE §14).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# SECURE_HSTS_PRELOAD is deliberately left False: preloading commits the whole domain to HTTPS-only in
# browsers and cannot be undone quickly. It waits for the domain decision (OD-04).
