"""The Celery app never falls back to development settings (AUD-03; FR-CNT-12, FR-CNT-14, NFR-SEC-4).

Importing `config.celery` neither loads settings nor connects to a database or the broker (the app is
configured lazily from "django.conf:settings"), so these subprocess runs touch no external service.
"""

import os
import subprocess
import sys

import pytest
from django.conf import settings


def _import_module(module: str, settings_module: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
    if settings_module is not None:
        env["DJANGO_SETTINGS_MODULE"] = settings_module
    return subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_importing_the_celery_app_without_a_settings_module_fails_closed():
    result = _import_module("config.celery", None)
    assert result.returncode != 0
    assert "DJANGO_SETTINGS_MODULE" in result.stderr
    assert "ImproperlyConfigured" in result.stderr


def test_an_empty_settings_module_variable_also_fails_closed():
    result = _import_module("config.celery", "")
    assert result.returncode != 0
    assert "DJANGO_SETTINGS_MODULE" in result.stderr


def test_importing_the_celery_app_with_a_settings_module_succeeds():
    result = _import_module("config.celery", "config.settings.test")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("module", ["config.wsgi", "config.asgi"])
def test_the_wsgi_and_asgi_entry_points_fail_closed_without_a_settings_module(module):
    # `config/__init__.py` imports the Celery app first, and neither wsgi.py nor asgi.py has a default, so a
    # server started without the variable refuses to start.
    result = _import_module(module, None)
    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "DJANGO_SETTINGS_MODULE" in result.stderr
