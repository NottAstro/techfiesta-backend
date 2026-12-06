"""Background job execution (NFR-SYS-1; A-78 Celery + Redis)."""

from __future__ import annotations

import pytest
from django.conf import settings


@pytest.mark.srs("NFR-SYS-1", scope="infrastructure")
def test_diagnostic_task_runs_through_the_celery_app():
    from apps.core.tasks import ping

    assert ping.apply().get() == "pong"


def test_celery_app_is_configured_from_django_settings_and_discovers_app_tasks():
    from config import celery_app

    assert celery_app.conf.broker_url == settings.CELERY_BROKER_URL
    assert celery_app.conf.timezone == "Asia/Kolkata"
    assert "core.ping" in celery_app.tasks
