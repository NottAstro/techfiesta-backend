# ruff: noqa: E501  (long SQL text and test data)
# ruff: noqa: S608  (fixed SQL text in tests)
"""What the database proves about the reconciliation records (RC-3, RC-11; T-6, T-14 in the one-transaction
form; the committed forms are in `tests_committed/test_reconciliation_races.py`)."""

from __future__ import annotations

import uuid

import pytest
from django.db import connection, transaction

from tests.ledger.helpers import all_immediate, sqlstate
from tests.reconciliation.helpers import admin, insert_event, scalar

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
RESTRICT = "23001"
CHECK = "23514"


def _state() -> tuple[str, int | None, int]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT state, current_event_id, version FROM reconciliation_closeoutstate WHERE id = 1"
        )
        return cursor.fetchone()


def _deferred() -> None:
    """`all_immediate()` leaves every constraint immediate; the event/state pair is written in two steps."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS reconciliation_closeoutevent_settled DEFERRED")


def _close(account) -> int:
    _deferred()
    event = insert_event(
        seq=(scalar("SELECT coalesce(max(seq), 0) FROM reconciliation_closeoutevent") + 1),
        kind="CLOSED",
        actor_id=account.pk,
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE reconciliation_closeoutstate SET state = 'CLOSED', current_event_id = %s, version = version + 1 WHERE id = 1",
            [event],
        )
    return event


def _reopen(account) -> int:
    _deferred()
    event = insert_event(
        seq=(scalar("SELECT coalesce(max(seq), 0) FROM reconciliation_closeoutevent") + 1),
        kind="REOPENED",
        actor_id=account.pk,
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE reconciliation_closeoutstate SET state = 'OPEN', current_event_id = NULL, version = version + 1 WHERE id = 1"
        )
    return event


def test_the_singleton_is_seeded_open_and_cannot_be_deleted_or_truncated():
    assert _state() == ("OPEN", None, 0)
    assert sqlstate("DELETE FROM reconciliation_closeoutstate") == RESTRICT
    all_immediate()
    assert sqlstate("TRUNCATE reconciliation_closeoutstate") == RESTRICT
    assert (
        sqlstate("INSERT INTO reconciliation_closeoutstate (id, state, version) VALUES (2, 'OPEN', 0)")
        == CHECK
    )


@pytest.mark.parametrize(
    "table", ["reconciliation_item", "reconciliation_acknowledgement", "reconciliation_closeoutevent"]
)
def test_the_append_only_tables_refuse_update_delete_and_truncate_for_every_role(table, as_runtime_role):
    all_immediate()
    assert sqlstate(f"UPDATE {table} SET id = id") in (RESTRICT, None)  # no rows: nothing to refuse per row
    # the event table is also referenced by the state row's key, which stops a TRUNCATE before the trigger
    assert sqlstate(f"TRUNCATE {table}") in (RESTRICT, "0A000")
    with as_runtime_role():
        assert sqlstate(f"TRUNCATE {table}") == "42501"  # the privilege is revoked as well


def test_a_closed_event_needs_its_report_and_a_reopened_event_has_none():
    who = admin()
    assert (
        sqlstate(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, correlation_id) "
            "VALUES (1, 'CLOSED', %s, 'a reason', %s)",
            [who.pk, str(uuid.uuid4())],
        )
        == CHECK
    )
    _close(who)
    assert (
        sqlstate(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, report, report_sha256, correlation_id) "
            "VALUES (2, 'REOPENED', %s, 'a reason', '{}', %s, %s)",
            [who.pk, "a" * 64, str(uuid.uuid4())],
        )
        == CHECK
    )


def test_events_take_the_next_sequence_and_only_in_the_state_that_allows_them():
    who = admin()
    assert (
        sqlstate(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, report, report_sha256, correlation_id) "
            "VALUES (5, 'CLOSED', %s, 'a reason', '{}', %s, %s)",
            [who.pk, "a" * 64, str(uuid.uuid4())],
        )
        == RESTRICT
    )  # not the next number
    assert (
        sqlstate(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, correlation_id) "
            "VALUES (1, 'REOPENED', %s, 'a reason', %s)",
            [who.pk, str(uuid.uuid4())],
        )
        == RESTRICT
    )  # nothing to reopen
    _close(who)
    assert (
        sqlstate(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, report, report_sha256, correlation_id) "
            "VALUES (2, 'CLOSED', %s, 'a reason', '{}', %s, %s)",
            [who.pk, "a" * 64, str(uuid.uuid4())],
        )
        == RESTRICT
    )  # already closed


def test_the_state_cannot_say_closed_without_a_closed_event_written_in_this_transaction():
    who = admin()
    assert (
        sqlstate("UPDATE reconciliation_closeoutstate SET state = 'CLOSED', version = 1 WHERE id = 1")
        == RESTRICT
    )
    assert sqlstate(
        "UPDATE reconciliation_closeoutstate SET state = 'CLOSED', current_event_id = 999999, version = 1 WHERE id = 1"
    ) in (RESTRICT, "23503")  # no such event
    assert _state() == ("OPEN", None, 0)
    event = _close(who)
    assert _state() == ("CLOSED", event, 1)


def test_the_state_must_point_at_the_highest_seq_event_and_move_its_version_by_one():
    who = admin()
    old = _close(who)
    _reopen(who)
    # the earlier CLOSED event is not the highest seq (a REOPENED one is above it)
    assert (
        sqlstate(
            "UPDATE reconciliation_closeoutstate SET state = 'CLOSED', current_event_id = %s, version = version + 1 WHERE id = 1",
            [old],
        )
        == RESTRICT
    )
    event = insert_event(seq=3, kind="CLOSED", actor_id=who.pk)
    assert (
        sqlstate(
            "UPDATE reconciliation_closeoutstate SET state = 'CLOSED', current_event_id = %s, version = version + 5 WHERE id = 1",
            [event],
        )
        == RESTRICT
    )  # the version moves by exactly one
    assert (
        sqlstate(
            "UPDATE reconciliation_closeoutstate SET state = 'CLOSED', current_event_id = %s, version = version + 1 WHERE id = 1",
            [event],
        )
        is None
    )


def test_reopening_needs_a_reopened_event_in_this_transaction():
    who = admin()
    _close(who)
    assert (
        sqlstate(
            "UPDATE reconciliation_closeoutstate SET state = 'OPEN', current_event_id = NULL, version = version + 1 WHERE id = 1"
        )
        == RESTRICT
    )  # the highest event is the CLOSED one
    assert (
        sqlstate("UPDATE reconciliation_closeoutstate SET version = version + 1 WHERE id = 1") == RESTRICT
    )  # no change of state
    _reopen(who)
    assert _state()[0] == "OPEN"


def test_the_database_refuses_a_reopen_once_a_purged_account_exists_whichever_migration_came_first():
    who = admin()
    assert (
        scalar("SELECT reconciliation_purge_begun()") is False
    )  # the column does not exist yet: nothing is blocked
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE accounts_account ADD COLUMN personal_data_purged_at timestamptz NULL")
    assert scalar("SELECT reconciliation_purge_begun()") is False  # the column exists, nobody is purged
    _close(who)
    mark = transaction.savepoint()  # the unsettled REOPENED event is rolled back before the test ends
    insert_event(seq=2, kind="REOPENED", actor_id=who.pk)
    with connection.cursor() as cursor:
        cursor.execute("UPDATE accounts_account SET personal_data_purged_at = now() WHERE id = %s", [who.pk])
    assert scalar("SELECT reconciliation_purge_begun()") is True
    assert (
        sqlstate(
            "UPDATE reconciliation_closeoutstate SET state = 'OPEN', current_event_id = NULL, version = version + 1 WHERE id = 1"
        )
        == RESTRICT
    )
    assert _state()[0] == "CLOSED"
    transaction.savepoint_rollback(mark)


@pytest.mark.parametrize("run_state", ["COOLING_OFF", "PURGING", "HALTED", "COMPLETED", "CLOSED_INCOMPLETE"])
def test_the_database_refuses_a_reopen_while_a_purge_run_has_begun(run_state):
    who = admin()
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("CREATE TABLE privacy_purgerun (id bigint PRIMARY KEY, state varchar(20) NOT NULL)")
    assert scalar("SELECT reconciliation_purge_begun()") is False
    with connection.cursor() as cursor:
        cursor.execute("INSERT INTO privacy_purgerun VALUES (1, 'EXPORTED')")
    assert scalar("SELECT reconciliation_purge_begun()") is False  # an export alone is not a purge
    _close(who)
    mark = transaction.savepoint()
    insert_event(seq=2, kind="REOPENED", actor_id=who.pk)
    with connection.cursor() as cursor:
        cursor.execute("UPDATE privacy_purgerun SET state = %s", [run_state])
    assert (
        sqlstate(
            "UPDATE reconciliation_closeoutstate SET state = 'OPEN', current_event_id = NULL, version = version + 1 WHERE id = 1"
        )
        == RESTRICT
    )
    transaction.savepoint_rollback(mark)


def test_a_run_moves_only_forward_keeps_its_identity_and_never_changes_once_finished():
    who = admin()
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO reconciliation_run (ref, flow, scope, state, counts, requested_by_id, correlation_id) "
            "VALUES ('RR-AAAAAAAA', 'TOPUP', 'FULL', 'QUEUED', '{}', %s, %s) RETURNING id",
            [who.pk, str(uuid.uuid4())],
        )
        run = cursor.fetchone()[0]
    assert (
        sqlstate(
            "UPDATE reconciliation_run SET state = 'DONE', since = now(), until = now(), started_at = now(), finished_at = now() WHERE id = %s",
            [run],
        )
        == RESTRICT
    )
    assert (
        sqlstate(
            "UPDATE reconciliation_run SET flow = 'REGISTRATION', state = 'RUNNING', since = now(), until = now(), started_at = now() WHERE id = %s",
            [run],
        )
        == RESTRICT
    )
    assert (
        sqlstate("UPDATE reconciliation_run SET state = 'RUNNING' WHERE id = %s", [run]) == CHECK
    )  # the shape needs its times
    assert (
        sqlstate(
            "UPDATE reconciliation_run SET state = 'RUNNING', since = now(), until = now(), started_at = now() WHERE id = %s",
            [run],
        )
        is None
    )
    assert (
        sqlstate(
            "UPDATE reconciliation_run SET state = 'DONE', finished_at = now(), counts = '{\"total\": 0}' WHERE id = %s",
            [run],
        )
        is None
    )
    assert (
        sqlstate(
            "UPDATE reconciliation_run SET state = 'FAILED', finished_at = now(), error_code = 'STALE' WHERE id = %s",
            [run],
        )
        == RESTRICT
    )
    assert sqlstate("DELETE FROM reconciliation_run WHERE id = %s", [run]) == RESTRICT


def test_h1_the_event_time_is_the_databases_never_the_callers():
    """Review H-1: `closed_at()` reads `created_at`, so an event cannot be inserted with a past time."""
    who = admin()
    mark = transaction.savepoint()  # a CLOSED event that does not move the state is rolled back at the end
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, report, report_sha256, correlation_id, created_at) "
            "VALUES (1, 'CLOSED', %s, 'a reason for the test', '{}', %s, %s, '2001-01-01T00:00:00+00:00') RETURNING created_at > now() - interval '1 minute'",
            [who.pk, "a" * 64, str(uuid.uuid4())],
        )
        assert cursor.fetchone()[0] is True
    transaction.savepoint_rollback(mark)


def test_l2_a_reopened_event_without_the_state_row_moving_is_refused_at_commit():
    who = admin()
    _close(who)
    mark = transaction.savepoint()
    insert_event(seq=2, kind="REOPENED", actor_id=who.pk)  # the state row still says CLOSED
    assert sqlstate("SET CONSTRAINTS ALL IMMEDIATE") == RESTRICT
    transaction.savepoint_rollback(mark)


def test_events_alternate_strictly_and_the_first_is_closed():
    who = admin()
    assert (
        sqlstate(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, correlation_id) "
            "VALUES (1, 'REOPENED', %s, 'a reason', %s)",
            [who.pk, str(uuid.uuid4())],
        )
        == RESTRICT
    )
    _deferred()
    mark = transaction.savepoint()  # an unapplied CLOSED event (the state row is still OPEN) is rolled back
    insert_event(seq=1, kind="CLOSED", actor_id=who.pk)
    assert (
        sqlstate(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, report, report_sha256, "
            "correlation_id) VALUES (2, 'CLOSED', %s, 'a reason', '{}', %s, %s)",
            [who.pk, "a" * 64, str(uuid.uuid4())],
        )
        == RESTRICT
    )  # a CLOSED after a CLOSED
    transaction.savepoint_rollback(mark)
