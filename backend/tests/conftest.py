"""Shared pytest fixtures.

Requirement traceability: tests that prove an SRS requirement carry an `srs` marker citing requirement and
AT IDs, or are named `test_AT_<AREA>_<NN>_...`; scripts/srs_trace.py reads both to set each requirement's
status in docs/REQUIREMENT_TRACEABILITY.md.
"""

from __future__ import annotations

import importlib.util
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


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
