"""Celery application (A-78; NFR-SYS-1 background and scheduled jobs).

Configured from Django settings with the CELERY_ prefix; tasks are discovered from each app's tasks.py.
Celery does not support Windows, so the local worker runs in a Linux container (docker compose, profile
"workers"); tests call tasks with .apply() and need no worker.
"""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("techfiesta")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
