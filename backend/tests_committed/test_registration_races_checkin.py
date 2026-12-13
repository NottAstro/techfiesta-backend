# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Check-in under concurrency (plan 4.6e section 9, races R-1 to R-5), on real worker connections that commit.
Run as its own session: `pytest tests_committed`.

R-6 (a scan against an Admin cancellation of the same registration) and R-7 (a scan against the event-cancellation
marker, in both orders) are at the end of this file; they run against slice 4.6d1's real column and edge. R-3 uses a probe transition
(the LIVE -> RESULTS_PENDING edge is 4.6f's): it takes the event and its gate `FOR NO KEY UPDATE`, as the real
`lifecycle.transition` does.

Every race builds NEW participants and events (registration, attendance and audit rows can never be deleted). The file is named to sort after the event and confirmation race files, whose clean-up deletes event rows.

MUTATIONS (outcomes recorded in the slice record): N-1 dropping `attendance_record_registration_key` and the row
lock lets R-1 write two records; N-3 skipping the event re-read after the gate lets R-3 commit a record after the
move; N-5 skipping the `cancelled_at` re-read lets R-7 check a participant in after the marker (expected, not yet run)."""

from __future__ import annotations

import sys
import uuid

import pytest
from django.db import connections, transaction
from django.db.backends.signals import connection_created
from django.db.models.functions import Now

from apps.accounts.models import Role
from apps.attendance import service
from apps.events import locks as event_locks
from apps.events.models import EventStaffAssignment, RegisterableEvent
from apps.registrations import checkout, selection
from apps.registrations.models import Registration
from tests.attendance.helpers import payload_of, staff_member
from tests.registrations.helpers import make_event, make_participant
from tests_committed.race import committed, pause_race

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-REG-28", "FR-REG-22", scope="infrastructure")]
THIS = sys.modules[__name__]


def probe_hook() -> None:
    """A no-op the probe transitions call while holding their locks; the races pause a holder here."""


@pytest.fixture(autouse=True)
def _short_lock_timeout():
    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


def world(*, participants: int = 1, role: str = Role.VOLUNTEER):
    """A committed event (opened free, then LIVE), a staff account assigned to it and confirmed participants.
    Each registration is made by the real zero-total checkout, so the counters and `registrations_verify`
    stay consistent (the rows can never be deleted, and later files in this directory verify the whole book)."""

    def make():
        with transaction.atomic():
            event = make_event(fee=0)
            staff = staff_member(role, event)
            payers = [make_participant() for _ in range(participants)]
        rows = []
        for payer in payers:
            checkout.submit(
                payer_id=payer.pk,
                entries=selection.Selection((selection.Entry(event.slug, None),), 0),
                request_key=f"race-{uuid.uuid4().hex[:20]}",
                correlation_id=uuid.uuid4(),
            )
            registration = Registration.objects.get(participant_id=payer.pk, event_id=event.pk)
            assert registration.state == "CONFIRMED"
            rows.append((registration, payer))
        RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE")
        return {
            "event": event.pk,
            "staff": staff.pk,
            "registrations": [(r.pk, r.ref, payload_of(r, event)) for r, _ in rows],
        }

    return committed(make)


def scan(w, index: int = 0, staff: int | None = None):
    return lambda: service.scan(
        actor_id=staff or w["staff"],
        body={"event_id": w["event"], "payload": w["registrations"][index][2], "device_label": None},
        session_key=None,
        correlation_id=uuid.uuid4(),
    )


def manual(w, staff: int, index: int = 0):
    return lambda: service.manual(
        actor_id=staff,
        body={
            "event_id": w["event"],
            "registration": w["registrations"][index][1],
            "reason": "Race",
            "attended_at": None,
            "device_label": None,
        },
        session_key=None,
        correlation_id=uuid.uuid4(),
    )


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def records(observer, registration_id: int) -> int:
    return scalar(
        observer,
        "SELECT count(*) FROM attendance_attendancerecord WHERE registration_id = %s",
        [registration_id],
    )


def test_race_R1_two_scans_of_one_qr_check_in_once(monkeypatch, observer):
    w = world()
    results = pause_race(
        monkeypatch, observer, scan(w), scan(w), owner=service, name="after_registration_locked"
    )
    assert results["first"][1]["outcome"] == "CHECKED_IN"
    assert results["second"][1]["outcome"] == "ALREADY_CHECKED_IN"
    assert records(observer, w["registrations"][0][0]) == 1
    assert (
        scalar(
            observer, "SELECT state FROM registrations_registration WHERE id = %s", [w["registrations"][0][0]]
        )
        == "CHECKED_IN"
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'attendance.checked_in' AND target_id = %s",
            [w["registrations"][0][1]],
        )
        == 1
    )


def test_race_R2_a_scan_against_a_manual_entry_leaves_one_record(monkeypatch, observer):
    w = world(role=Role.EVENT_COORDINATOR)
    results = pause_race(
        monkeypatch, observer, scan(w), manual(w, w["staff"]), owner=service, name="after_registration_locked"
    )
    assert results["first"][1]["outcome"] == "CHECKED_IN"
    assert results["second"][1]["outcome"] == "ALREADY_CHECKED_IN"
    assert records(observer, w["registrations"][0][0]) == 1


def _move(event_id: int):
    """Probe LIVE -> RESULTS_PENDING: the event and its gate `FOR NO KEY UPDATE`, as `lifecycle.transition`."""

    def run():
        with transaction.atomic():
            event_locks.lock_event(event_id)
            event_locks.lock_gate(event_id, event_locks.NO_KEY_UPDATE)
            probe_hook()
            RegisterableEvent.objects.filter(pk=event_id).update(state="RESULTS_PENDING", updated_at=Now())

    return run


def test_race_R3_a_move_out_of_live_holding_the_gate_refuses_the_waiting_scan(monkeypatch, observer):
    w = world()
    results = pause_race(monkeypatch, observer, _move(w["event"]), scan(w), owner=THIS, name="probe_hook")
    assert results["second"][:2] == ("refused", 409), results
    assert records(observer, w["registrations"][0][0]) == 0
    assert (
        scalar(observer, "SELECT state FROM events_registerableevent WHERE id = %s", [w["event"]])
        == "RESULTS_PENDING"
    )


def test_race_R3_a_scan_holding_the_gate_checks_in_before_the_move_and_the_move_waits(monkeypatch, observer):
    w = world()
    results = pause_race(
        monkeypatch, observer, scan(w), _move(w["event"]), owner=service, name="after_gate_locked"
    )
    assert results["first"][1]["outcome"] == "CHECKED_IN"
    recorded, moved_at = observer.execute(
        "SELECT (SELECT recorded_at FROM attendance_attendancerecord WHERE registration_id = %s),"
        " (SELECT updated_at FROM events_registerableevent WHERE id = %s)",
        [w["registrations"][0][0], w["event"]],
    ).fetchone()
    assert recorded <= moved_at  # never a record dated after the move


def _remove(assignment_id: int, by: int):
    def run():
        with transaction.atomic():
            event_locks.lock_rows(EventStaffAssignment, [assignment_id], event_locks.NO_KEY_UPDATE)
            probe_hook()
            EventStaffAssignment.objects.filter(pk=assignment_id).update(removed_at=Now(), removed_by_id=by)

    return run


def test_race_R4_a_volunteer_scan_against_the_removal_of_the_assignment(monkeypatch, observer):
    w = world()
    assignment, admin = (
        scalar(observer, "SELECT id FROM events_eventstaffassignment WHERE account_id = %s", [w["staff"]]),
        scalar(
            observer,
            "SELECT assigned_by_id FROM events_eventstaffassignment WHERE account_id = %s",
            [w["staff"]],
        ),
    )
    results = pause_race(
        monkeypatch, observer, _remove(assignment, admin), scan(w), owner=THIS, name="probe_hook"
    )
    assert results["second"][:2] == ("refused", 403), results  # the removal committed first: the scan sees it
    assert records(observer, w["registrations"][0][0]) == 0


def test_race_R5_a_scan_does_not_wait_for_a_holder_of_the_event_row(monkeypatch, observer):
    w = world()

    def hold():
        with transaction.atomic():
            event_locks.lock_event(
                w["event"]
            )  # the event row FOR NO KEY UPDATE (a confirmation, a capacity change)
            probe_hook()

    def quick_scan():
        with connections["default"].cursor() as cursor:
            cursor.execute("SET lock_timeout = '200ms'")
        return scan(w)()

    results = pause_race(
        monkeypatch, observer, hold, quick_scan, owner=THIS, name="probe_hook", second_blocks=False
    )
    assert results["second"][1]["outcome"] == "CHECKED_IN", results


# --- R-6 and R-7: against slice 4.6d1's cancellations ---------------------------------------------------------------


def _admin() -> int:
    from tests_committed.race import active_admin

    return active_admin()


def _marker(admin: int, event_pk: int):
    from apps.accounts.models import Account
    from apps.events import cancellation

    def run():
        event = RegisterableEvent.objects.get(pk=event_pk)
        cancellation.cancel_event(
            event_pk,
            {"reason": "Venue lost", "confirm": event.slug, "expected_version": event.version},
            actor=Account.objects.get(pk=admin),
            correlation_id=uuid.uuid4(),
        )
        return "cancelled"

    return run


@pytest.fixture
def _no_kick():
    """The marker's on-commit kick would run the cascade at once (eager Celery): these races drive it by hand."""
    from apps.events import cancellation
    from apps.registrations import event_cancellation

    cancellation.unregister(event_cancellation.kick)
    yield
    cancellation.register_after_commit(event_cancellation.kick)


def test_race_R7_the_marker_holding_the_gate_refuses_the_waiting_scan(monkeypatch, observer, _no_kick):
    from apps.events import blockers

    w = world()
    results = pause_race(
        monkeypatch,
        observer,
        _marker(_admin(), w["event"]),
        scan(w),
        owner=blockers,
        name="lock_gate_for_check",
    )
    assert results["first"][1] == "cancelled"
    assert results["second"][:2] == ("refused", 409), results
    assert records(observer, w["registrations"][0][0]) == 0  # nothing checked in after the marker


def test_race_R7_a_scan_holding_the_gate_checks_in_before_the_marker_and_the_marker_waits(
    monkeypatch, observer, _no_kick
):
    w = world()
    results = pause_race(
        monkeypatch, observer, scan(w), _marker(_admin(), w["event"]), owner=service, name="after_gate_locked"
    )
    assert results["first"][1]["outcome"] == "CHECKED_IN" and results["second"][1] == "cancelled"
    recorded, cancelled_at = observer.execute(
        "SELECT (SELECT recorded_at FROM attendance_attendancerecord WHERE registration_id = %s),"
        " (SELECT cancelled_at FROM events_registerableevent WHERE id = %s)",
        [w["registrations"][0][0], w["event"]],
    ).fetchone()
    assert recorded <= cancelled_at  # never a record dated after the marker


def test_race_R6_a_scan_against_an_admin_cancellation_of_the_same_registration(
    monkeypatch, observer, _no_kick
):
    from apps.accounts.models import Account
    from apps.registrations import cancellation as registration_cancellation

    w = world()
    admin = _admin()
    registration_pk, ref, _ = w["registrations"][0]

    def cancel():
        registration_cancellation.cancel_registration(
            ref, {"reason": "Disqualified."}, actor=Account.objects.get(pk=admin), correlation_id=uuid.uuid4()
        )
        return "cancelled"

    results = pause_race(
        monkeypatch, observer, cancel, scan(w), owner=event_locks, name="lock_event", second_blocks=False
    )
    # the cancellation held the event but had not yet touched the row, so the scan finished first
    assert results["second"][1]["outcome"] == "CHECKED_IN" and results["first"][1] == "cancelled"
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE id = %s", [registration_pk])
        == "CANCELLED"
    )
    assert records(observer, registration_pk) == 1  # a check-in is never undone: the record is kept
    recorded, cancelled_at = observer.execute(
        "SELECT (SELECT recorded_at FROM attendance_attendancerecord WHERE registration_id = %s),"
        " (SELECT cancelled_at FROM registrations_registration WHERE id = %s)",
        [registration_pk, registration_pk],
    ).fetchone()
    assert recorded <= cancelled_at


def test_race_R6b_a_cancellation_holding_the_row_makes_the_scan_wait_and_the_scan_is_then_refused(
    monkeypatch, observer, _no_kick
):
    """Review F2: `cancel_locked` takes the registration row lock BEFORE it reads the row, so a scan cannot slip in
    between the read and the UPDATE. The scan waits, then finds the row CANCELLED and is refused; no record exists,
    and the audit's `previous_state` is the state the cancellation really judged."""
    from apps.accounts.models import Account
    from apps.registrations import cancellation as registration_cancellation

    w = world()
    admin = _admin()
    registration_pk, ref, _ = w["registrations"][0]

    def cancel():
        registration_cancellation.cancel_registration(
            ref, {"reason": "Disqualified."}, actor=Account.objects.get(pk=admin), correlation_id=uuid.uuid4()
        )
        return "cancelled"

    results = pause_race(
        monkeypatch, observer, cancel, scan(w), owner=registration_cancellation, name="after_row_read"
    )
    assert results["first"][1] == "cancelled"
    assert results["second"][1]["outcome"] == "REFUSED" and results["second"][1]["reason"] == "CANCELLED"
    assert records(observer, registration_pk) == 0
    assert (
        scalar(
            observer,
            "SELECT metadata->>'previous_state' FROM audit_auditlog WHERE action = 'registration.cancelled' AND target_id = %s",
            [ref],
        )
        == "CONFIRMED"
    )
