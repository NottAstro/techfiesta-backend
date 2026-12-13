# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long docstring lines)
"""The event-cancellation columns, CHECKs, index and trigger of `events.0004` (slice 4.6d1; plan 4.6d section 4).

The marker is terminal IN THE DATABASE (RL-2): set once as a whole, never changed, and once it is set the
event's `state` and `archived_at` never change either. Every CHECK branch is proven with a NULL variant, so
a branch that passes on NULL cannot hide (the 4.6c review's finding class). Raw SQL runs as the owner, so a
constraint and not a missing privilege refuses the row."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from apps.accounts.models import Role
from apps.events.models import RegisterableEvent
from tests.festival.fest_helpers import make_account
from tests.registrations.helpers import make_event

pytestmark = [pytest.mark.django_db]

CHECK_VIOLATION = "23514"
RESTRICT_VIOLATION = "23001"
NOW = "now()"


def _event(state: str = "REGISTRATION_OPEN") -> RegisterableEvent:
    return make_event(state=state, fee=0)


def _try(statement: str, params=()) -> tuple[str | None, str | None]:
    """(SQLSTATE, constraint name) of the failure of `statement`, or (None, None) when it succeeds."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        cause = exc.__cause__
        return getattr(cause, "sqlstate", None), getattr(
            getattr(cause, "diag", None), "constraint_name", None
        )
    return None, None


def _update(event: RegisterableEvent, assignments: str, params=()) -> tuple[str | None, str | None]:
    return _try(f"UPDATE events_registerableevent SET {assignments} WHERE id = %s", [*params, event.pk])


def _marker(event: RegisterableEvent, admin, reason: str = "The venue is unavailable.") -> None:
    sqlstate, name = _update(
        event, f"cancelled_at = {NOW}, cancelled_by_id = %s, cancel_reason = %s", [admin.pk, reason]
    )
    assert (sqlstate, name) == (None, None)


def _row(event: RegisterableEvent) -> dict:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT state, archived_at, cancelled_at, cancel_reason, cancellation_completed_at, places_taken "
            "FROM events_registerableevent WHERE id = %s",
            [event.pk],
        )
        names = [c.name for c in cursor.description]
        return dict(zip(names, cursor.fetchone(), strict=True))


@pytest.fixture
def admin():
    return make_account(Role.ADMIN)


# --- The CHECKs, each branch with its NULL variants ------------------------------------------------------------


def test_a_not_cancelled_event_has_all_four_columns_null_and_is_accepted():
    row = _row(_event())
    assert (row["cancelled_at"], row["cancel_reason"], row["cancellation_completed_at"]) == (None, None, None)


@pytest.mark.parametrize(
    "assignments",
    [
        "cancelled_at = now()",  # no admin, no reason
        "cancelled_at = now(), cancelled_by_id = {admin}",  # no reason
        "cancelled_at = now(), cancel_reason = 'Reason'",  # no admin
        "cancelled_by_id = {admin}",  # an admin with no instant
        "cancel_reason = 'Reason'",  # a reason with no instant
        "cancelled_by_id = {admin}, cancel_reason = 'Reason'",  # no instant
    ],
)
def test_the_three_marker_columns_are_set_together_or_not_at_all(assignments, admin):
    sqlstate, name = _update(_event(), assignments.format(admin=admin.pk))
    assert (sqlstate, name) == (CHECK_VIOLATION, "events_event_cancel_complete")


@pytest.mark.parametrize("state", ["DRAFT", "RESULTS_PENDING", "ADMIN_FINALIZED", "SETTLED"])
def test_only_published_to_live_can_carry_the_marker(state, admin):
    event = _event(state="REGISTRATION_OPEN")
    # The event's own state is changed in the same statement (a trigger-free update of an unmarked event).
    sqlstate, name = _update(
        event,
        "state = %s, cancelled_at = now(), cancelled_by_id = %s, cancel_reason = 'Reason'",
        [state, admin.pk],
    )
    assert sqlstate == CHECK_VIOLATION and name in {
        "events_event_cancel_state",
        "events_event_published_stamped",
    }


@pytest.mark.parametrize("state", ["PUBLISHED", "REGISTRATION_OPEN", "REGISTRATION_CLOSED", "LIVE"])
def test_each_cancellable_state_accepts_the_marker(state, admin):
    event = _event(state=state)
    _marker(event, admin)
    assert _row(event)["state"] == state


def test_a_cancelled_event_cannot_also_be_archived(admin):
    event = _event(state="PUBLISHED")
    sqlstate, name = _update(
        event,
        "archived_at = now(), archived_by_id = %s, cancelled_at = now(), cancelled_by_id = %s, "
        "cancel_reason = 'Reason'",
        [admin.pk, admin.pk],
    )
    assert (sqlstate, name) == (CHECK_VIOLATION, "events_event_cancel_not_archived")


@pytest.mark.parametrize("reason", ["", "x" * 501])
def test_the_reason_is_one_to_five_hundred_characters(reason, admin):
    sqlstate, name = _update(
        _event(), "cancelled_at = now(), cancelled_by_id = %s, cancel_reason = %s", [admin.pk, reason]
    )
    assert (sqlstate, name) == (CHECK_VIOLATION, "events_event_cancel_reason_len")


def test_a_five_hundred_character_reason_is_accepted(admin):
    event = _event()
    _marker(event, admin, "x" * 500)
    assert len(_row(event)["cancel_reason"]) == 500


def test_completion_needs_the_marker_and_cannot_precede_it(admin):
    event = _event()
    # With no marker the trigger answers first; the CHECK is the second layer for the same statement.
    sqlstate, _ = _update(event, "cancellation_completed_at = now()")
    assert sqlstate == RESTRICT_VIOLATION
    _marker(event, admin)
    sqlstate, name = _update(event, "cancellation_completed_at = cancelled_at - interval '1 second'")
    assert (sqlstate, name) == (CHECK_VIOLATION, "events_event_cancel_done")


# --- The trigger: the marker is terminal ---------------------------------------------------------------------


def test_the_marker_never_changes_once_set(admin):
    event = _event()
    _marker(event, admin)
    other = make_account(Role.ADMIN)
    for assignments, params in (
        ("cancel_reason = 'Another reason'", []),
        ("cancelled_at = cancelled_at + interval '1 minute'", []),
        ("cancelled_by_id = %s", [other.pk]),
        ("cancelled_at = NULL, cancelled_by_id = NULL, cancel_reason = NULL", []),
    ):
        sqlstate, _ = _update(event, assignments, params)
        assert sqlstate == RESTRICT_VIOLATION, assignments
    assert _row(event)["cancel_reason"] == "The venue is unavailable."


@pytest.mark.parametrize("state", ["REGISTRATION_CLOSED", "LIVE", "PUBLISHED"])
def test_a_cancelled_event_keeps_its_state(state, admin):
    event = _event(state="REGISTRATION_OPEN")
    _marker(event, admin)
    sqlstate, _ = _update(event, "state = %s", [state])
    assert sqlstate == RESTRICT_VIOLATION
    assert _row(event)["state"] == "REGISTRATION_OPEN"


def test_a_cancelled_event_is_never_archived_even_by_the_trigger(admin):
    """The CHECK `events_event_cancel_not_archived` and the trigger both refuse it; the trigger answers
    first, so the SQLSTATE is the restrict violation."""
    event = _event(state="PUBLISHED")
    _marker(event, admin)
    sqlstate, _ = _update(event, "archived_at = now(), archived_by_id = %s", [admin.pk])
    assert sqlstate == RESTRICT_VIOLATION


def test_completion_is_set_once_after_the_marker_and_never_in_the_same_statement(admin):
    event = _event()
    sqlstate, name = _update(
        event,
        "cancelled_at = now(), cancelled_by_id = %s, cancel_reason = 'Reason', "
        "cancellation_completed_at = now()",
        [admin.pk],
    )
    assert sqlstate == RESTRICT_VIOLATION
    _marker(event, admin)
    assert _update(event, "cancellation_completed_at = now()") == (None, None)
    sqlstate, _ = _update(event, "cancellation_completed_at = now() + interval '1 hour'")
    assert sqlstate == RESTRICT_VIOLATION
    sqlstate, _ = _update(event, "cancellation_completed_at = NULL")
    assert sqlstate == RESTRICT_VIOLATION


def test_the_counters_and_the_version_stay_writable_after_the_marker(admin):
    """The cascade returns places (`capacity.release`) and the marker bumps `version`: neither may be caught."""
    event = _event()
    _marker(event, admin)
    assert _update(event, "places_taken = 0, places_reserved = 0, version = version + 1") == (None, None)


def test_an_event_cannot_be_inserted_already_cancelled(admin):
    event = _event()
    sqlstate, _ = _try(
        "INSERT INTO events_registerableevent (ref, title, slug, state, first_published_at, category_id, "
        "created_by_id, updated_at, cancelled_at, cancelled_by_id, cancel_reason) "
        "SELECT 'EV-ZZZZZZZZ', 'Born cancelled', 'born-cancelled', state, first_published_at, category_id, "
        "created_by_id, now(), now(), %s, 'Reason' FROM events_registerableevent WHERE id = %s",
        [admin.pk, event.pk],
    )
    assert sqlstate == RESTRICT_VIOLATION


# --- Names, index, foreign key ---------------------------------------------------------------------------------


def test_every_named_constraint_index_and_trigger_exists():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'events_registerableevent'::regclass "
            "AND conname LIKE 'events_event_cancel%'"
        )
        assert {r[0] for r in cursor.fetchall()} == {
            "events_event_cancel_complete",
            "events_event_cancel_state",
            "events_event_cancel_done",
            "events_event_cancel_not_archived",
            "events_event_cancel_reason_len",
        }
        cursor.execute(
            "SELECT pg_get_indexdef(indexrelid) FROM pg_index WHERE indexrelid = "
            "'events_event_cancel_open_idx'::regclass"
        )
        definition = cursor.fetchone()[0]
        assert "cancelled_at IS NOT NULL" in definition and "cancellation_completed_at IS NULL" in definition
        cursor.execute("SELECT tgname FROM pg_trigger WHERE tgname = 'events_cancellation_guard'")
        assert cursor.fetchall() == [("events_cancellation_guard",)]


def test_the_cancelling_admin_is_a_deferred_foreign_key(admin):
    event = _event()
    _marker(event, admin)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT condeferrable, condeferred FROM pg_constraint WHERE conrelid = "
            "'events_registerableevent'::regclass AND contype = 'f' AND conkey = "
            "ARRAY[(SELECT attnum FROM pg_attribute WHERE attrelid = 'events_registerableevent'::regclass "
            "AND attname = 'cancelled_by_id')]"
        )
        assert cursor.fetchall() == [(True, True)]


def test_the_not_cancelled_event_still_updates_normally():
    event = _event()
    assert _update(event, "state = 'REGISTRATION_CLOSED', archived_at = NULL") == (None, None)
    assert _row(event)["state"] == "REGISTRATION_CLOSED"
