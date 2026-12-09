"""Shared pytest fixtures.

Requirement traceability: tests that prove an SRS requirement carry an `srs` marker citing requirement and
AT IDs, or are named `test_AT_<AREA>_<NN>_...`; scripts/srs_trace.py reads both to set each requirement's
status in docs/REQUIREMENT_TRACEABILITY.md.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# Production settings require TF_CACHE_URL (SD-42). Tests that import them, in-process or in a subprocess,
# need a value. The test settings themselves use an in-memory cache, and no test or app start-up connects to
# this value. When the variable is unset, the default is deliberately unreachable, never the development
# Redis: `.invalid` is reserved and never resolves (RFC 6761), and port 1 is not a Redis port. Any accidental
# connection therefore fails closed instead of reaching real infrastructure. A value set explicitly in the
# environment (an isolated test Redis, for example) is kept unchanged. The refusal without the variable is
# proven in a subprocess with it removed (tests/accounts/test_throttles.py).
UNREACHABLE_CACHE_URL = "redis://tf-test-cache-unset.invalid:1/1"
os.environ.setdefault("TF_CACHE_URL", UNREACHABLE_CACHE_URL)
# Likewise for the production-only credential settings (Phase 2 Task 6); test settings use their own values.
os.environ.setdefault("TF_CREDENTIAL_HMAC_KEY", "in-process-import-only-not-a-real-key")
os.environ.setdefault("TF_SETUP_LINK_BASE_URL", "https://admin.test.invalid/setup-password")
os.environ.setdefault("TF_PRIVATE_MEDIA_ROOT", "in-process-import-only")
# Production requires an explicit trusted-proxy count (AUD-02, OD-22); 0 = no proxy. The refusal without it is
# proven in a subprocess with the variable removed (tests/core/test_client_address.py).
os.environ.setdefault("TF_TRUSTED_PROXY_COUNT", "0")


COMMITTED_TESTS = Path(__file__).resolve().parents[1] / "tests_committed"


def pytest_collection_modifyitems(config, items):
    """The committed-row tests commit real rows (and append-only audit rows) and need a database of their own:
    never collect them in this session (mirror of the guard in tests_committed/conftest.py)."""
    mixed = [item.nodeid for item in items if COMMITTED_TESTS in Path(str(item.path)).resolve().parents]
    if mixed:
        raise pytest.UsageError(
            "tests_committed/ must run as its own session (`pytest tests_committed`), never together with "
            f"tests/. Also collected: {mixed[:3]}"
        )


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "credential_sweep_exempt: the test plants a credential on purpose; the suite-wide credential sweep "
        "(tests/security/credential_sweep.py) still collects but does not fail it",
    )


SWEEP_KEY = pytest.StashKey()
REQUEST_KEY = pytest.StashKey()


@pytest.fixture(autouse=True)
def credential_sweep(request, monkeypatch):
    """Suite-wide credential sweep (AT-SEC-08 / NFR-SEC-4, infrastructure scope): see
    tests/security/credential_sweep.py. Collection starts here; the verdict is given by the call-phase hook
    below, while the test's database transaction is still open. Yields the live `Sweep`."""
    from django.test import Client

    from apps.accounts import credentials
    from tests.security.credential_sweep import Sweep

    sweep = Sweep()
    request.node.stash[SWEEP_KEY] = sweep
    request.node.stash[REQUEST_KEY] = request

    def mint(name, kind, pick=lambda result: result[0]):
        original = getattr(credentials, name)

        @functools.wraps(original)
        def wrapper(*args, **kwargs):
            result = original(*args, **kwargs)
            sweep.add(pick(result), kind)
            return result

        monkeypatch.setattr(credentials, name, wrapper)

    mint("issue_otp", "otp")
    mint("issue_setup_token", "setup_token")
    mint("issue_reset_token", "reset_token")
    mint("new_temporary_password", "temporary_password", pick=lambda result: result)

    from django.test.client import RequestFactory

    # Client has no `generic` of its own (it inherits RequestFactory's, which returns the response because
    # `Client.request` does). Wrapping it on Client therefore adds one: refuse to patch if Django ever
    # defines it there, so the wrapper can never silently replace a real override.
    assert "generic" not in Client.__dict__, "django.test.Client now defines generic(): rework the sweep hook"
    original_generic = RequestFactory.generic

    def generic(self, method, path, data="", *args, **kwargs):
        sweep.note_request(data)
        response = original_generic(self, method, path, data, *args, **kwargs)
        sweep.note_response(method, str(path).split("?")[0], response)
        return response

    monkeypatch.setattr(Client, "generic", generic)  # an inherited attribute: raising stays on
    sweep.attach_logging()
    yield sweep
    sweep.detach_logging()


# pytest-django 4.x resolves `django_db` marks and the db fixtures through one helper fixture
# (`_django_db_helper`): it is in the test's fixture names exactly when the test may touch the database.
DB_FIXTURES = {
    "_django_db_helper",
    "db",
    "transactional_db",
    "django_db_reset_sequences",
    "django_db_serialized_rollback",
}


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """The sweep's verdict: after the test body, before its fixtures (and database) are torn down. A test that
    already failed keeps its own failure; one marked `credential_sweep_exempt` plants credentials on
    purpose. The database part is judged only for a test that has database access (a test without
    `django_db` cannot be read from)."""
    outcome = yield
    sweep = item.stash.get(SWEEP_KEY, None)
    if sweep is not None and item.get_closest_marker("credential_sweep_exempt") is None:
        request = item.stash.get(REQUEST_KEY, None)
        database = request is not None and bool(DB_FIXTURES & set(request.fixturenames))
        problems = sweep.violations(database=database)
        if problems:
            pytest.fail(
                "credential sweep found a credential outside its allowed places:\n  " + "\n  ".join(problems),
                pytrace=False,
            )
    return outcome


@pytest.fixture(autouse=True)
def _empty_cache():
    """Rate-limit counters and OTP locks never leak from one test into another."""
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


# 1_800_000_000 is a multiple of every rate-limit window size (15 minutes, 30 minutes, 1 hour). One second
# in, so no test can sit on, or cross, a window boundary however long it runs.
THROTTLE_PIN = 1_800_000_001.0
assert (THROTTLE_PIN - 1) % 3600 == 0


@pytest.fixture(autouse=True)
def _pinned_throttle_clock(monkeypatch):
    """The default clock of every rate limiter and OTP lock is fixed at the start of an hour plus one second,
    so a counter can never roll into a new window mid-test. A test that passes its own `clock=` is unaffected.
    The fixture's value carries the pinned instant and the real function for the tests of the default."""
    from types import SimpleNamespace

    from apps.accounts import throttles

    original = throttles._now
    monkeypatch.setattr(throttles, "_now", lambda: THROTTLE_PIN)
    return SimpleNamespace(now=THROTTLE_PIN, original=original)


@pytest.fixture
def as_runtime_role(db):
    """Context manager: run statements as the restricted runtime role inside the test's transaction.

    Tests connect as the owner (it must create the test database), so privilege restrictions are proven by
    switching to the real runtime role with SET LOCAL ROLE rather than assumed from configuration.
    """
    from django.conf import settings
    from django.db import connection
    from psycopg import sql

    @contextmanager
    def switch():
        connection.ensure_connection()
        role = sql.Identifier(settings.DB_RUNTIME_ROLE).as_string(connection.connection)
        with connection.cursor() as cursor:
            cursor.execute(f"SET LOCAL ROLE {role}")
        try:
            yield
        finally:
            with connection.cursor() as cursor:
                cursor.execute("RESET ROLE")

    return switch


@pytest.fixture(scope="session")
def srs_trace():
    """The documentation tool scripts/srs_trace.py, loaded as a module."""
    spec = importlib.util.spec_from_file_location("srs_trace", REPO_ROOT / "scripts" / "srs_trace.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["srs_trace"] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def srs_doc(srs_trace):
    """The parsed SRS (docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md)."""
    return srs_trace.load(srs_trace.DEFAULT_SRS)


@pytest.fixture(autouse=True)
def pin_trusted_proxy_count(settings):
    """No proxy in front during tests: a developer's TF_TRUSTED_PROXY_COUNT must never change a test's
    behaviour (AUD-02). A test that needs another count sets `settings.TRUSTED_PROXY_COUNT` itself."""
    settings.TRUSTED_PROXY_COUNT = 0
