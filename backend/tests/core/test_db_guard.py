"""The shared raw-connection database guard (no database needed)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests import db_guard

TESTS_DIR = Path(__file__).resolve().parents[1]
SCANNED_DIRS = (TESTS_DIR, TESTS_DIR.parent / "tests_committed")  # no raw connection helper outside db_guard


class _Cursor:
    def __init__(self, name):
        self.name = name

    def fetchone(self):
        return (self.name,)


class _Conn:
    def __init__(self, name):
        self.name = name
        self.closed = False

    def execute(self, _sql):
        return _Cursor(self.name)

    def close(self):
        self.closed = True


def test_guard_accepts_throwaway_database(monkeypatch):
    monkeypatch.setenv("TF_DB_NAME", "techfiesta")
    assert db_guard.assert_throwaway_database(_Conn("test_techfiesta")) == "test_techfiesta"


def test_guard_exits_for_development_name(monkeypatch):
    monkeypatch.setenv("TF_DB_NAME", "test_dev")
    with pytest.raises(pytest.exit.Exception) as exc:
        db_guard.assert_throwaway_database(_Conn("test_dev"))
    assert exc.value.returncode == 3


def test_guard_exits_for_non_test_name(monkeypatch):
    monkeypatch.setenv("TF_DB_NAME", "techfiesta")
    with pytest.raises(pytest.exit.Exception) as exc:
        db_guard.assert_throwaway_database(_Conn("techfiesta"))
    assert exc.value.returncode == 3


def test_connect_guarded_closes_and_exits_on_failure(monkeypatch):
    monkeypatch.setenv("TF_DB_NAME", "techfiesta")
    conn = _Conn("techfiesta")
    seen = {}

    def fake_connect(**params):
        seen.update(params)
        return conn

    monkeypatch.setattr(db_guard.psycopg, "connect", fake_connect)
    with pytest.raises(pytest.exit.Exception):
        db_guard.connect_guarded(host="h", autocommit=True)
    assert conn.closed
    assert seen == {"host": "h", "autocommit": True}


def test_connect_guarded_returns_open_connection_for_test_database(monkeypatch):
    monkeypatch.setenv("TF_DB_NAME", "techfiesta")
    conn = _Conn("test_techfiesta")
    monkeypatch.setattr(db_guard.psycopg, "connect", lambda **params: conn)
    assert db_guard.connect_guarded(host="h") is conn
    assert not conn.closed


def test_no_raw_psycopg_connect_outside_guard():
    needle = "psycopg." + "connect("
    offenders = [
        str(path.relative_to(TESTS_DIR.parent))
        for root in SCANNED_DIRS
        for path in root.rglob("*.py")
        if path.name != "db_guard.py" and needle in path.read_text("utf-8")
    ]
    assert offenders == []
