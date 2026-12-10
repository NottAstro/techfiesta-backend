"""TD-22: database timeouts, deadlock retry and the 503 mapping (4.4a plan section 6, LG-15 to LG-17; TB-66).

The runtime role's connections carry `lock_timeout` 15 s, `statement_timeout` 30 s and
`idle_in_transaction_session_timeout` 180 s, set per connection through the libpq `options` parameter; the
owner
role (migrations, tests) sets none. The real-connection races (race 12, race 14) are in
`tests_committed/test_db_timeouts.py`."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.db import OperationalError, connection, transaction

from apps.core.db import retry, timeouts
from apps.core.errors import ErrorCode
from apps.core.exception_handler import handle_exception
from config.settings.base import DB_RUNTIME_TIMEOUTS, database_settings

pytestmark = pytest.mark.django_db

OPTIONS = "-c lock_timeout=15s -c statement_timeout=30s -c idle_in_transaction_session_timeout=180s"


class _Cause(Exception):
    """Stands in for a psycopg error: Django keeps the driver's error as `__cause__`, with its `sqlstate`."""

    def __init__(self, sqlstate: str):
        super().__init__("driver error carrying SELECT secret FROM somewhere")
        self.sqlstate = sqlstate


def _database_error(sqlstate: str) -> OperationalError:
    error = OperationalError("could not finish: SELECT secret_column FROM some_table WHERE x = 'value'")
    error.__cause__ = _Cause(sqlstate)
    return error


def test_the_runtime_role_gets_the_three_timeouts_as_connection_options_and_the_owner_role_none():
    """Mutation (expected, not yet run): putting the options on the owner role as well would make
    migrations and
    the test suites time out; dropping them leaves a stuck lock to wait forever."""
    assert database_settings("runtime")["default"]["OPTIONS"] == {"options": OPTIONS}
    assert "OPTIONS" not in database_settings("owner")["default"]
    # the test settings connect as the owner role: Django adds an empty OPTIONS, with no libpq options in it
    assert not settings.DATABASES["default"].get("OPTIONS", {}).get("options")
    assert DB_RUNTIME_TIMEOUTS == {
        "lock_timeout": "15s",
        "statement_timeout": "30s",
        "idle_in_transaction_session_timeout": "180s",
    }


def test_the_idle_timeout_exceeds_the_worst_smtp_send_made_while_an_account_lock_is_held():
    """SD-86 and the 4.15a record: about 10 operations at EMAIL_TIMEOUT each, plus margin. A later
    EMAIL_TIMEOUT
    change cannot break this silently."""
    idle = int(DB_RUNTIME_TIMEOUTS["idle_in_transaction_session_timeout"].removesuffix("s"))
    lock = int(DB_RUNTIME_TIMEOUTS["lock_timeout"].removesuffix("s"))
    statement = int(DB_RUNTIME_TIMEOUTS["statement_timeout"].removesuffix("s"))
    assert idle > settings.EMAIL_TIMEOUT * 10 + 30
    assert statement > lock  # a lock wait reports 55P03, not 57014


def test_local_timeouts_set_local_for_the_transaction_and_restore_the_earlier_values():
    def show(name):
        with connection.cursor() as cursor:
            cursor.execute(f"SHOW {name}")
            return cursor.fetchone()[0]

    before = (show("lock_timeout"), show("statement_timeout"))
    with timeouts.local_timeouts(lock=0.25, statement=2):
        assert (show("lock_timeout"), show("statement_timeout")) == ("250ms", "2s")
        assert show("idle_in_transaction_session_timeout") == "0"  # untouched
    assert (show("lock_timeout"), show("statement_timeout")) == before
    with pytest.raises(ValueError):
        with timeouts.local_timeouts(lock=-1):
            pass


def test_local_timeouts_refuse_to_run_outside_a_transaction(monkeypatch):
    monkeypatch.setattr(timeouts, "connection", SimpleNamespace(in_atomic_block=False))
    with pytest.raises(RuntimeError):
        with timeouts.local_timeouts(lock=1):
            pass


def test_retry_on_conflict_runs_once_when_nested_inside_a_transaction():
    calls = []

    def deadlock():
        calls.append(1)
        raise _database_error("40P01")

    with pytest.raises(OperationalError):
        retry.retry_on_conflict(deadlock)  # the test's own transaction is open: no retry is possible
    assert len(calls) == 1


def test_retry_on_conflict_retries_only_deadlocks_and_serialization_failures_and_logs_each_retry(
    monkeypatch, caplog
):
    monkeypatch.setattr(retry, "connection", SimpleNamespace(in_atomic_block=False))  # as a real caller is
    sleeps: list[float] = []

    def flaky(state):
        attempts = []

        def run():
            attempts.append(1)
            if len(attempts) <= state:
                raise _database_error("40P01" if len(attempts) % 2 else "40001")
            return "done"

        return run, attempts

    run, attempts = flaky(2)
    with caplog.at_level(logging.WARNING, logger="apps.core.db.retry"):
        assert retry.retry_on_conflict(run, sleep=sleeps.append) == "done"
    assert len(attempts) == 3 and len(sleeps) == 2 and all(0 < s <= 0.2 for s in sleeps)
    assert [r.getMessage() for r in caplog.records] == [
        "Retrying after SQLSTATE 40P01 (attempt 1 of 3 failed).",
        "Retrying after SQLSTATE 40001 (attempt 2 of 3 failed).",
    ]
    run, attempts = flaky(5)  # still failing after the last attempt: the error is raised unchanged
    with pytest.raises(OperationalError):
        retry.retry_on_conflict(run, sleep=sleeps.append)
    assert len(attempts) == 3
    for sqlstate in ("55P03", "57014", "23505"):  # never retried: a lock wait would triple
        calls = []

        def once(sqlstate=sqlstate, calls=calls):
            calls.append(1)
            raise _database_error(sqlstate)

        with pytest.raises(OperationalError):
            retry.retry_on_conflict(once, sleep=sleeps.append)
        assert len(calls) == 1
    other = []

    def not_a_database_error():
        other.append(1)
        raise ValueError("untouched")

    with pytest.raises(ValueError):
        retry.retry_on_conflict(not_a_database_error)
    assert len(other) == 1


@pytest.mark.srs("FR-LDG-5", scope="infrastructure")
def test_a_retried_engine_run_posts_once_because_the_postings_are_idempotent_by_key(monkeypatch):
    """`fn` must be idempotent (documented in `core/db/retry.py`): the ledger's postings are, by key."""
    from apps.ledger import engine
    from apps.ledger.models import LedgerEntry
    from apps.ledger.types import EntryType
    from tests.ledger.helpers import credit, make_participant, src

    monkeypatch.setattr(retry, "connection", SimpleNamespace(in_atomic_block=False))
    from apps.ledger import sources

    sources.register("probe", "A test-only business event")  # before src(): a Source needs a registered type
    participant, source, attempts = make_participant(), src(), []

    def post_then_fail_once():
        attempts.append(1)
        entry = credit(participant, 5, EntryType.QUEST_REWARD, source)
        if len(attempts) == 1:
            raise _database_error("40P01")  # the transaction ended after the posting: it is run again
        return entry

    entry = engine.run(post_then_fail_once)
    assert len(attempts) == 2 and entry.replayed
    assert LedgerEntry.objects.filter(participant=participant).count() == 1


@pytest.mark.srs("FR-API-5", scope="infrastructure")
@pytest.mark.parametrize("sqlstate", ["55P03", "57014", "40P01", "40001"])
def test_a_lock_timeout_a_statement_timeout_or_a_surviving_deadlock_answers_503_with_retry_after(
    sqlstate, caplog
):
    """LG-17. The log names the view and the SQLSTATE only, never the SQL text."""
    context = {"view": SimpleNamespace(), "request": SimpleNamespace(path="/api/coins/balance")}
    with caplog.at_level(logging.WARNING, logger="apps.core.api"):
        response = handle_exception(_database_error(sqlstate), context)
    assert response.status_code == 503 and response["Retry-After"] == "2"
    assert response.data["code"] == ErrorCode.SERVER_ERROR and response.data["ok"] is False
    assert "SELECT" not in str(response.data) and "secret_column" not in str(response.data)
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert sqlstate in messages and "SELECT" not in messages and "secret_column" not in messages
    assert not any(record.exc_info for record in caplog.records)  # no traceback carrying the statement


@pytest.mark.srs("FR-API-5", scope="infrastructure")
def test_any_other_database_error_is_still_a_generic_500():
    context = {"view": SimpleNamespace(), "request": SimpleNamespace(path="/api/x")}
    response = handle_exception(_database_error("08006"), context)
    assert response.status_code == 500 and response.data["code"] == ErrorCode.SERVER_ERROR
    assert "Retry-After" not in response


@pytest.mark.srs("FR-API-5", scope="infrastructure")
def test_a_statement_timeout_inside_local_timeouts_surfaces_as_the_original_57014_and_answers_503():
    """Review M-3. Mutation (expected, not yet run): restoring the values in a `finally` runs a statement
    in the
    aborted transaction and replaces the 57014 with 25P02 (InFailedSqlTransaction), which the API answers
    500."""
    with pytest.raises(OperationalError) as raised, transaction.atomic():
        with timeouts.local_timeouts(statement=0.05), connection.cursor() as cursor:
            cursor.execute("SELECT pg_sleep(2)")
    assert retry.sqlstate_of(raised.value) == "57014"
    response = handle_exception(
        raised.value, {"view": SimpleNamespace(), "request": SimpleNamespace(path="/x")}
    )
    assert response.status_code == 503 and response["Retry-After"] == "2"
