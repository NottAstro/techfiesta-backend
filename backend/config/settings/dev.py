"""Local development on the Windows host (Phase 1 assumption A1)."""

from .base import *  # noqa: F403
from .base import env_list

DEBUG = True
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost")

# Development email is the console backend, and the worker's console IS the developer's mailbox (OTPs, setup
# links). Since B-02 the worker's logging goes through the credential-redaction filter
# (CELERY_WORKER_HIJACK_ROOT_LOGGER = False in base.py), so stdout redirected into logging would redact the
# setup-link token. In development only, print emails to the real stdout instead; production keeps Celery's
# default redirect, so a stray print there is still redacted.
CELERY_WORKER_REDIRECT_STDOUTS = False
