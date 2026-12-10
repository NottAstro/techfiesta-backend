"""Settings invariants that do not need the database."""

import os
import subprocess
import sys

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured

from config.settings import base


@pytest.mark.srs("FR-API-8", "FR-DATA-20", scope="infrastructure")
def test_operational_timezone_is_asia_kolkata_with_aware_timestamps():
    assert settings.TIME_ZONE == "Asia/Kolkata"
    assert settings.USE_TZ is True


@pytest.mark.srs("FR-SYS-3", scope="infrastructure")
def test_one_primary_postgresql_database():
    assert list(settings.DATABASES) == ["default"]
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"


def test_custom_account_model_is_the_user_model():
    assert settings.AUTH_USER_MODEL == "accounts.Account"
    assert get_user_model()._meta.label == "accounts.Account"


@pytest.mark.srs("NFR-SEC-1", scope="infrastructure")
def test_production_password_hasher_is_argon2():
    # Test settings use a fast hasher; the shared (production) configuration must be Argon2 only.
    assert base.PASSWORD_HASHERS == ["django.contrib.auth.hashers.Argon2PasswordHasher"]


def test_django_admin_site_is_not_installed():
    # Phase 1 assumption A5: §16.2 Account has no is_staff/is_superuser; the Admin Portal is the admin UI.
    assert "django.contrib.admin" not in settings.INSTALLED_APPS


@pytest.mark.srs("FR-RBAC-3", "FR-API-3", scope="infrastructure")
def test_api_is_closed_by_default_and_authenticates_only_through_the_session_class():
    # Phase 1 asserted an empty authentication list "until authentication exists"; since Phase 2 Task 3 the
    # one class is the account-bound session with CSRF on every unsafe request (SD-29, SD-33).
    rest = settings.REST_FRAMEWORK
    assert rest["DEFAULT_AUTHENTICATION_CLASSES"] == [
        "apps.accounts.authentication.CsrfEnforcingSessionAuthentication"
    ]
    assert rest["DEFAULT_PERMISSION_CLASSES"] == ["rest_framework.permissions.IsAuthenticated"]
    assert rest["DEFAULT_RENDERER_CLASSES"] == ["rest_framework.renderers.JSONRenderer"]


@pytest.mark.srs("FR-DATA-6", "FR-DATA-16", scope="infrastructure")
def test_runtime_role_is_the_default_connection_and_owner_is_explicit():
    assert base.database_settings("runtime")["default"]["USER"] == base.DB_RUNTIME_ROLE
    assert base.database_settings("owner")["default"]["USER"] == base.DB_OWNER_ROLE
    assert base.DB_RUNTIME_ROLE != base.DB_OWNER_ROLE
    with pytest.raises(ImproperlyConfigured):
        base.database_settings("superuser")


@pytest.mark.srs("NFR-SEC-4", scope="infrastructure")
def test_production_settings_refuse_to_start_without_a_secret_key():
    env = {k: v for k, v in os.environ.items() if k != "DJANGO_SECRET_KEY"}
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.prod"
    result = subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr
