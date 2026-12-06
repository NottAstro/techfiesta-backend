"""Test settings.

Tests connect as the migration-owner role because Django must create the test database. Tests that prove a
privilege restriction switch to the runtime role with SET ROLE (see tests/conftest.py), so restrictions are
verified against the real role rather than assumed.
"""

from .base import *  # noqa: F403
from .base import database_settings

DATABASES = database_settings("owner")

# Fast hashing keeps the suite quick. AT-ACC-14 asserts the production hasher (base.PASSWORD_HASHERS)
# separately.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

CELERY_TASK_ALWAYS_EAGER = True
