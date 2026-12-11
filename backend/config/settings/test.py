"""Test settings.

Tests connect as the migration-owner role because Django must create the test database. Tests that prove a
privilege restriction switch to the runtime role with SET ROLE (see tests/conftest.py), so restrictions are
verified against the real role rather than assumed.
"""

import os
import tempfile
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import database_settings

DATABASES = database_settings("owner")

# Concurrent test runs (for example, several engineers or agents on one machine) would otherwise share
# `test_<TF_DB_NAME>`, and pytest-django drops an existing test database before creating it, so one run can
# destroy another's mid-flight. An optional suffix gives a run its own throwaway database. The name keeps the
# `test_` prefix that tests_committed/conftest.py requires before any raw write.
_TEST_DB_SUFFIX = os.environ.get("TF_TEST_DB_SUFFIX", "")
if _TEST_DB_SUFFIX:
    if not _TEST_DB_SUFFIX.replace("_", "").isalnum():
        raise ImproperlyConfigured("TF_TEST_DB_SUFFIX may contain only letters, digits and underscores.")
    DATABASES["default"]["TEST"] = {"NAME": f"test_{DATABASES['default']['NAME']}_{_TEST_DB_SUFFIX}"}

# Fast hashing keeps the suite quick. AT-ACC-14 asserts the production hasher (base.PASSWORD_HASHERS)
# separately.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

CELERY_TASK_ALWAYS_EAGER = True

# A fixed, test-only credential key (never used outside the test database).
CREDENTIAL_HMAC_KEY = "test-only-credential-hmac-key-0123456789abcdef0123456789abcdef"  # noqa: S105
SETUP_LINK_BASE_URL = "https://admin.test.invalid/setup-password"
# 4.5: the fake gateway's webhook secrets, test-only (each at least 32 characters; two, as in a rotation).
PAYMENT_PROVIDER = "fake"
PAYMENT_FAKE_ALLOWED = True  # the one place besides DEBUG where the fake gateway may be selected
PAYMENT_WEBHOOK_SECRETS = [
    "test-only-payment-webhook-secret-A-0123456789abcdef",
    "test-only-payment-webhook-secret-B-0123456789abcdef",
]
PAYMENT_KEY_ID = "fake_key_id_test"
# Uploads never land in the repository during tests; upload tests point this at their own temporary directory.
PRIVATE_MEDIA_ROOT = str(Path(tempfile.gettempdir()) / "techfiesta-test-private-media")

# Rate limits and lockouts run against a per-process memory cache in tests only (SD-42); the Redis behaviour,
# fail-closed included, is covered by integration tests that build their own cache.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "tf-tests"}}
