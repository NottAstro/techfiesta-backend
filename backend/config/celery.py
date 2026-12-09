"""Celery application (A-78; NFR-SYS-1 background and scheduled jobs).

Configured from Django settings with the CELERY_ prefix; tasks are discovered from each app's tasks.py.
Celery does not support Windows, so the local worker runs in a Linux container (docker compose, profile
"workers"); tests call tasks with .apply() and need no worker.
"""

import os

from celery import Celery
from django.core.exceptions import ImproperlyConfigured

# Fail closed: there is deliberately no default. A worker or beat started without the variable would run
# development settings (console email backend marking mail SENT while printing OTPs and links; DEBUG on).
# The entry point must name the settings module: manage.py (development default) and pytest (`--ds`) set it
# before importing `config`; WSGI/ASGI servers, the worker and beat must have it in their environment
# (NFR-SEC-4, FR-CNT-12).
if not os.environ.get("DJANGO_SETTINGS_MODULE"):
    raise ImproperlyConfigured(
        "DJANGO_SETTINGS_MODULE is not set. Set it explicitly (for example config.settings.prod) "
        "before starting Celery or importing config.celery."
    )

app = Celery("techfiesta")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
