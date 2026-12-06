"""Production settings. Every secret is required from the environment; the process fails fast without it."""

from .base import *  # noqa: F403

DEBUG = False

# TLS terminates at the platform load balancer, which sets X-Forwarded-Proto (ARCHITECTURE §14).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# SECURE_HSTS_PRELOAD is deliberately left False: preloading commits the whole domain to HTTPS-only in
# browsers and cannot be undone quickly. It waits for the domain decision (OD-04).
