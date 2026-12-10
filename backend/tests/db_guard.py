"""Shared guard: raw psycopg connections in tests may only reach the throwaway test database."""

from __future__ import annotations

import os

import psycopg
import pytest


def assert_throwaway_database(conn) -> str:
    """The connection must be to a throwaway `test_*` database, never the development one."""
    name = conn.execute("SELECT current_database()").fetchone()[0]
    development = os.environ.get("TF_DB_NAME")
    if not name.startswith("test_") or name == development:
        pytest.exit(
            f"refusing raw writes: connected to {name!r}, which is not a throwaway test_* database "
            f"distinct from the development database {development!r}",
            returncode=3,
        )
    return name


def connect_guarded(**params):
    """`psycopg.connect(**params)`; closes it and aborts the run if it is not a test database."""
    conn = psycopg.connect(**params)
    try:
        assert_throwaway_database(conn)
    except BaseException:
        conn.close()
        raise
    return conn
