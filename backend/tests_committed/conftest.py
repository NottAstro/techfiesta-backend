"""Fixtures and safeguards for the committed-row tests (Task 10 plan §9.4; Milestone A isolation guards).

These tests commit real rows from worker threads, including append-only audit rows that can never be deleted.
They live outside `testpaths = ["tests"]`, so the default `pytest` run never collects them, and run as their
own invocation (`pytest tests_committed`), which gets its own throwaway test database, created and dropped by
pytest-django. The safeguards below refuse every way of running them against anything else:

- `--reuse-db` is refused (a reused database would carry committed rows from an earlier run);
- a session that also collects tests outside this directory is refused (it would share one database with
  tests that assume an empty one); `tests/conftest.py` mirrors this in the other direction;
- before the raw demotion below, the connection must be to a `test_*` database that is not the development
  database named by `TF_DB_NAME`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from django.db import connection

from tests.db_guard import assert_throwaway_database, connect_guarded

HERE = Path(__file__).resolve().parent
PURGE_RACES = "test_zz_purge_races.py"


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Refuse `--reuse-db` and any session that collects tests outside `tests_committed/` (run in this
    process after collection; no database has been touched yet).

    Also put the purge races last, whatever order the files were named or shuffled in (4.15b L-3): a purge
    cannot be undone, and the purged accounts and runs it commits would make the reconciliation races' reopen
    be refused."""
    outside = [item.nodeid for item in items if HERE not in Path(str(item.path)).resolve().parents]
    if outside:
        raise pytest.UsageError(
            "tests_committed/ must run as its own session (`pytest tests_committed`): it commits rows that "
            f"other tests must never see. Also collected outside it: {outside[:3]}"
        )
    if config.getoption("reuse_db", default=False):
        raise pytest.UsageError(
            "tests_committed/ must never run with --reuse-db: it commits rows and needs a fresh database."
        )
    items.sort(key=lambda item: Path(str(item.path)).name == PURGE_RACES)


@pytest.fixture(autouse=True)
def _celery_join_flag_restored():
    """Eager tasks save and restore a process-wide "do not join" flag (`celery.result.denied_join_result`).
    Two worker threads running tasks at once can restore it out of order and leave it set, which then fails a
    later test's `apply().get()` with "Never call result.get() within a task". Each test starts with it clear.
    """
    from celery._state import _set_task_join_will_block

    _set_task_join_will_block(False)
    yield
    _set_task_join_will_block(False)


@pytest.fixture(autouse=True)
def _empty_cache():
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


# 1_800_000_000 is a multiple of every rate-limit window size, as in tests/conftest.py: one second in, so a
# test that goes through a rate-limited endpoint cannot cross a window boundary. This suite does not load
# tests/conftest.py, so it pins the clock itself.
THROTTLE_PIN = 1_800_000_001.0


@pytest.fixture(autouse=True)
def _pinned_throttle_clock(monkeypatch):
    from apps.accounts import throttles

    monkeypatch.setattr(throttles, "_now", lambda: THROTTLE_PIN)


def raw_params() -> dict:
    db = connection.settings_dict
    keys = [
        ("host", "HOST"),
        ("port", "PORT"),
        ("dbname", "NAME"),
        ("user", "USER"),
        ("password", "PASSWORD"),
    ]
    return {key: db[name] for key, name in keys}


@pytest.fixture
def observer(db):
    """An autocommit connection outside the test's transaction: it sees what the workers commit."""
    conn = connect_guarded(**raw_params(), autocommit=True)
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def _no_active_admin_left(observer):
    """Each test starts and ends with no `ADMIN` account at all, because committed accounts cannot be deleted
    (their audit rows reference them) and `create_first_admin` refuses while any Admin account exists (T10-D).
    Leftover Admins are demoted and suspended directly, on this throwaway database only."""
    assert_throwaway_database(observer)
    neutralise = "UPDATE accounts_account SET role = 'VOLUNTEER', state = 'SUSPENDED' WHERE role = 'ADMIN'"
    observer.execute(neutralise)
    yield
    assert_throwaway_database(observer)
    observer.execute(neutralise)


@pytest.fixture(autouse=True)
def _no_challenge_signal_dispatch(monkeypatch):
    """4.9c: a committed confirmation would run the eager condition task from a racing thread. Celery's
    eager mode keeps its "inside a task" flag per process, so two threads can leave it set and break another
    test's `apply().get()`. A lost dispatch is what the minute job is for."""
    from apps.challenges import signals

    monkeypatch.setattr(signals, "_dispatch", lambda registration_ids: None)
