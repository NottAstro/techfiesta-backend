# ruff: noqa: E501  (long lines in test data)
"""The event-cancellation cascade (slice 4.6d1 CP-3; plan 4.6d RL-4, RL-5, RL-27, B-6, B-8; H-h; ED-10).

The marker is set through the service; `event_cancellation.run()` is the beat job's body. Payments are real signed
fake-gateway deliveries. A refund is never built (FR-REG-34): every payment row is the same after every path."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts.models import Account, AccountState
from apps.audit.models import AuditLog
from apps.events.models import RegisterableEvent
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.notifications.models import EmailLog
from apps.payments.models import Payment
from apps.registrations import cancellation, event_cancellation, verify
from apps.registrations.models import CapacityReservation, OrderStateChange, Registration, RegistrationOrder
from tests.payments.helpers import capture_event, webhook
from tests.registrations.cancel_world import (
    REASON,
    admin,
    cancel_event,
    held,
    ledger_sources,
    paid,
    rewarded_event,
    unpaid,
)
from tests.registrations.helpers import checkout, client_for, make_event, make_participant, set_confirmed

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.fixture(autouse=True)
def _sources():
    ledger_sources()


def _clean() -> None:
    assert verify.problems() == []
    assert ledger_verify.problems(strict_corrections=True) == []


def _event(**over) -> RegisterableEvent:
    return rewarded_event(**over)


@pytest.mark.srs("FR-REG-35", "FR-REG-36", "FR-REG-37", scope="infrastructure")
def test_the_cascade_cancels_every_live_row_reverses_every_reward_and_completes_once():
    event = _event(capacity=5)
    a, b = paid(event), paid(event)
    held_row = held(event)
    who = cancel_event(event)
    payments = list(Payment.objects.order_by("pk").values_list("pk", "state"))
    result = event_cancellation.run()
    assert result["cancelled"] == 3 and result["completed"] == 1 and result["errors"] == 0
    for row in (a, b, held_row):
        stored = Registration.objects.get(pk=row.pk)
        assert (stored.state, stored.cancelled_by_id, stored.cancellation_reason) == (
            "CANCELLED",
            who.pk,
            "The venue is unavailable.",
        )
    assert stored.qr_invalidated_at is not None or not stored.qr_token
    assert ReversalRequest.objects.count() == 2  # the held row has no reward
    assert {r.requested_by_id for r in ReversalRequest.objects.all()} == {who.pk}
    event.refresh_from_db()
    assert event.places_taken == 0 and event.cancellation_completed_at is not None
    for row in (a, b):
        assert LedgerEntry.objects.filter(participant=row.participant, type="REVERSAL").count() == 1
    assert list(Payment.objects.order_by("pk").values_list("pk", "state")) == payments
    assert EmailLog.objects.filter(template="registration_cancelled").count() == 3
    done = AuditLog.objects.get(action="config.event_cancellation_completed")
    assert (
        done.metadata["cancelled"] == 3
        and done.metadata["coins_reversed"] == 100
        and done.metadata["shortfall_total"] == 0
    )
    assert (
        AuditLog.objects.filter(action="registration.cancelled", reason="The venue is unavailable.").count()
        == 3
    )
    _clean()
    assert event_cancellation.run() == {
        "orders_closed": 0,
        "cancelled": 0,
        "blocked": 0,
        "skipped": 0,
        "completed": 0,
        "errors": 0,
    }
    assert AuditLog.objects.filter(action="config.event_cancellation_completed").count() == 1  # stamped once


@pytest.mark.srs("FR-REG-35", scope="infrastructure")
def test_an_open_order_fails_with_its_payment_cancelled_its_row_cancelled_and_its_sibling_void():
    event, sibling = _event(), _event()
    payer, payment, ref = unpaid(event, extra=(sibling,))
    who = cancel_event(event)
    result = event_cancellation.run()
    assert result["orders_closed"] == 1 and result["completed"] == 1
    order = RegistrationOrder.objects.get(ref=ref)
    assert order.state == "FAILED" and order.failed_at is not None
    mine = Registration.objects.get(order=order, event=event)
    assert (mine.state, mine.cancelled_by_id) == ("CANCELLED", who.pk) and mine.qr_token is None
    other = Registration.objects.get(order=order, event=sibling)
    assert (other.state, other.void_reason) == ("VOID", "ORDER_FAILED")  # B-8: the payer loses that place too
    assert set(CapacityReservation.objects.filter(order=order).values_list("state", "release_reason")) == {
        ("RELEASED", "ORDER_FAILED")
    }
    history = list(
        OrderStateChange.objects.filter(order=order)
        .order_by("id")
        .values_list("to_state", "cause", "actor_type")
    )
    assert history[-1] == ("FAILED", "EVENT_CANCELLED", "STAFF")
    payment.refresh_from_db()
    assert payment.state == "CANCELLED"
    assert not ReversalRequest.objects.exists()  # an unpaid order had nothing to reverse
    assert EmailLog.objects.filter(template="registration_cancelled", account=payer).count() == 1
    _clean()
    # the payer may start again for the sibling at once
    assert checkout(client_for(payer), [sibling], sibling.fee_amount).status_code == 201


def test_a_capture_that_lands_after_the_marker_cancels_its_row_issues_no_reward_and_leaves_the_payment_success():
    event, sibling = _event(capacity=2), _event()
    payer, payment, ref = unpaid(event, extra=(sibling,))
    who = cancel_event(event)
    assert webhook(capture_event(payment)).status_code == 200
    order = RegistrationOrder.objects.get(ref=ref)
    assert order.state == "PAID"
    mine = Registration.objects.get(order=order, event=event)
    assert (mine.state, mine.cancelled_by_id, mine.base_coins_awarded, mine.qr_token) == (
        "CANCELLED",
        who.pk,
        None,
        None,
    )
    assert mine.cancellation_reason == "The venue is unavailable."
    assert CapacityReservation.objects.get(order=order, event=event).release_reason == "EVENT_CANCELLED"
    other = Registration.objects.get(order=order, event=sibling)
    assert other.state == "CONFIRMED" and other.base_coins_awarded == 50  # the sibling confirms as usual
    event.refresh_from_db()
    assert event.places_taken == 0 and event.places_reserved == 0
    payment.refresh_from_db()
    assert payment.state == "SUCCESS"  # nothing is refunded (FR-REG-34)
    assert LedgerEntry.objects.filter(participant=payer, type="REGISTRATION_REWARD").count() == 1
    assert event_cancellation.run()["completed"] == 1
    _clean()


@pytest.mark.srs("FR-REG-37", scope="infrastructure")
def test_a_pending_coin_manager_request_blocks_the_unit_which_is_listed_and_retried():
    from tests.ledger.correction_helpers import manager, reject, reverse

    event = _event()
    row = paid(event)
    reward = LedgerEntry.objects.get(type="REGISTRATION_REWARD", participant=row.participant)
    waiting = reverse(manager(), reward.ref).request
    who = cancel_event(event)
    first = event_cancellation.run()
    assert first["blocked"] == 1 and first["completed"] == 0
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"
    listed = event_cancellation.blocked_units(RegisterableEvent.objects.get(pk=event.pk))
    assert [(u["ref"], u["code"]) for u in listed] == [(row.ref, "REVERSAL_PENDING")]
    event.refresh_from_db()
    assert event.cancellation_completed_at is None  # never completed with a live row
    reject(who, waiting)
    second = event_cancellation.run()
    assert second["cancelled"] == 1 and second["completed"] == 1
    _clean()


@pytest.mark.srs("FR-REG-35", scope="infrastructure")
def test_an_inactive_marker_admin_blocks_the_units_and_another_admin_can_cancel_a_listed_row_directly():
    event = _event()
    row = paid(event)
    who = cancel_event(event)
    Account.objects.filter(pk=who.pk).update(state=AccountState.SUSPENDED)
    result = event_cancellation.run()
    assert result["blocked"] == 1 and result["cancelled"] == 0 and result["completed"] == 0
    listed = event_cancellation.blocked_units(RegisterableEvent.objects.get(pk=event.pk))
    assert [(u["ref"], u["code"]) for u in listed] == [(row.ref, "AUTHORITY_INACTIVE")]
    other = admin()
    outcome = cancellation.cancel_registration(
        row.ref, {"reason": REASON}, actor=other, correlation_id=uuid.uuid4()
    )
    assert outcome.replayed is False and outcome.reversal.recovered == 50
    assert Registration.objects.get(pk=row.pk).cancelled_by_id == other.pk
    Account.objects.filter(pk=who.pk).update(state=AccountState.ACTIVE)
    assert event_cancellation.run()["completed"] == 1  # the paused cascade resumes and finishes
    _clean()


def test_a_direct_cancel_of_a_row_the_cascade_has_not_listed_is_refused():
    from apps.core.errors import ApiError

    event = _event()
    row = paid(event)
    cancel_event(event)
    with pytest.raises(ApiError) as refused:
        cancellation.cancel_registration(
            row.ref, {"reason": REASON}, actor=admin(), correlation_id=uuid.uuid4()
        )
    assert refused.value.status == 409 and "being cancelled" in refused.value.errors["registration"]


def test_a_team_events_rows_are_blocked_and_listed_never_guessed():
    event = make_event(fee=10000, participation_mode="TEAM", min_team_size=2, max_team_size=4)
    row = set_confirmed(make_participant(), event)
    cancel_event(event)
    result = event_cancellation.run()
    assert result["blocked"] == 1 and result["cancelled"] == 0 and result["completed"] == 0
    assert [(u["code"]) for u in event_cancellation.blocked_units(event)] == ["TEAM_ROWS"]
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"


def test_a_crash_after_the_reversal_rolls_the_unit_back_and_the_rerun_reverses_exactly_once(monkeypatch):
    event = _event()
    row = paid(event)
    cancel_event(event)
    calls = []

    def boom():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the worker died")

    monkeypatch.setattr(event_cancellation, "after_unit", boom)
    first = event_cancellation.run()
    assert first["errors"] == 1 and first["cancelled"] == 0
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED" and not ReversalRequest.objects.exists()
    event_cancellation._FAILED.clear()  # the backoff after a failure (F3) would hold the row for a while
    second = event_cancellation.run()
    assert second["cancelled"] == 1 and second["completed"] == 1
    assert ReversalRequest.objects.count() == 1 and LedgerEntry.objects.filter(type="REVERSAL").count() == 1
    _clean()


def test_the_beat_task_runs_the_cascade_and_is_scheduled():
    from django.conf import settings

    from apps.registrations import tasks

    assert (
        settings.CELERY_BEAT_SCHEDULE["cancel-event-registrations"]["task"]
        == "registrations.cancel_event_registrations"
    )
    event = _event()
    paid(event)
    cancel_event(event)
    assert tasks.cancel_event_registrations.apply().get()["cancelled"] == 1


def test_the_progress_read_counts_what_remains_then_reports_completion():
    from apps.events import cancellation as marker

    event = _event()
    paid(event)
    cancel_event(event)
    event.refresh_from_db()
    before = marker.progress(event)
    assert (
        before["remaining"] == {"open_orders": 0, "registrations": 1, "teams": 0}
        and before["completed_at"] is None
    )
    event_cancellation.run()
    event.refresh_from_db()
    after = marker.progress(event)
    assert (
        after["remaining"]["registrations"] == 0
        and after["completed_at"] is not None
        and after["blocked"] == []
    )


def test_the_dry_run_counts_the_coins_to_reverse_and_the_participants_who_may_not_cover_it():
    from apps.events import cancellation as marker
    from apps.ledger.types import EntryType
    from tests.ledger.helpers import cid, posting, src

    event = _event()
    a = paid(event)
    paid(event)
    with posting([a.participant]) as session:
        session.debit(
            participant=a.participant.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=40,
            source=src(),
            correlation_id=cid(),
        )
    counts = marker.gather_counts(event)
    assert counts["coins_to_reverse"] == 100 and counts["expected_shortfall_participants"] == 1
    assert counts["registrations"]["CONFIRMED"] == 2 and counts["participants"] == 2


# --- Review M1, M2 and the lows ----------------------------------------------------------------------------------


@pytest.mark.srs("FR-REG-36", scope="infrastructure")
def test_a_row_blocked_by_a_pending_request_does_not_spend_the_budget_of_the_rows_behind_it():
    from tests.ledger.correction_helpers import manager, reverse

    event = _event()
    blocked_row, free_row = paid(event), paid(event)
    reward = LedgerEntry.objects.get(type="REGISTRATION_REWARD", participant=blocked_row.participant)
    reverse(manager(), reward.ref)
    cancel_event(event)
    result = event_cancellation.run(limit=1)  # one unit of work: the blocked row must not take it
    assert result["cancelled"] == 1 and result["blocked"] == 1
    assert Registration.objects.get(pk=free_row.pk).state == "CANCELLED"
    assert Registration.objects.get(pk=blocked_row.pk).state == "CONFIRMED"


def test_a_blocked_event_is_judged_once_before_any_lock_and_cannot_starve_the_next_event():
    first, second = _event(), _event()
    stuck = paid(first)
    ok = paid(second)
    who = cancel_event(first)
    cancel_event(second)
    Account.objects.filter(pk=who.pk).update(state=AccountState.SUSPENDED)  # the first event's Admin only
    result = event_cancellation.run(limit=1)
    assert result["blocked"] >= 1
    assert Registration.objects.get(pk=stuck.pk).state == "CONFIRMED"
    assert Registration.objects.get(pk=ok.pk).state == "CANCELLED"  # the blocked event did not take the unit


def test_a_team_event_does_not_spend_the_budget_either():
    team = make_event(fee=10000, participation_mode="TEAM", min_team_size=2, max_team_size=4)
    set_confirmed(make_participant(), team)
    cancel_event(team)
    solo = _event()
    row = paid(solo)
    cancel_event(solo)
    result = event_cancellation.run(limit=1)
    assert result["cancelled"] == 1 and result["blocked"] == 1
    assert Registration.objects.get(pk=row.pk).state == "CANCELLED"


@pytest.mark.srs("FR-REG-35", scope="infrastructure")
def test_the_direct_cancel_refuses_a_team_events_row():
    from apps.core.errors import ApiError

    team = make_event(fee=10000, participation_mode="TEAM", min_team_size=2, max_team_size=4)
    row = set_confirmed(make_participant(), team)
    with pytest.raises(ApiError) as refused:
        cancellation.cancel_registration(
            row.ref, {"reason": REASON}, actor=admin(), correlation_id=uuid.uuid4()
        )
    assert refused.value.status == 409 and "roster tools" in refused.value.errors["registration"]
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"


def test_a_row_that_fails_every_run_does_not_spend_the_budget_of_the_rows_behind_it(monkeypatch):
    """Review F3: a unit that fails is not retried for a while, so it cannot starve the rows behind it."""
    event = _event()
    bad, good = paid(event), paid(event)
    cancel_event(event)
    real = cancellation.cancel_locked

    def flaky(*, row, **kwargs):
        if row.pk == bad.pk:
            raise RuntimeError("this row always fails")
        return real(row=row, **kwargs)

    monkeypatch.setattr(cancellation, "cancel_locked", flaky)
    event_cancellation._FAILED.clear()
    first = event_cancellation.run(limit=1)  # the bad row takes the one unit and fails
    assert first["errors"] == 1 and first["cancelled"] == 0
    second = event_cancellation.run(limit=1)  # it is skipped without a unit: the good row gets it
    assert second["cancelled"] == 1 and second["errors"] == 1
    assert Registration.objects.get(pk=good.pk).state == "CANCELLED"
    assert Registration.objects.get(pk=bad.pk).state == "CONFIRMED"
    event_cancellation._FAILED.clear()


def test_a_participant_with_no_balance_row_is_cancelled_not_skipped_forever():
    event = make_event(fee=0, capacity=3)
    row = set_confirmed(make_participant(), event)
    RegisterableEvent.objects.filter(pk=event.pk).update(
        places_taken=1
    )  # the seeded row stands for a paid one
    assert not LedgerEntry.objects.filter(participant=row.participant).exists()
    cancel_event(event)
    result = event_cancellation.run()
    assert result["cancelled"] == 1 and result["skipped"] == 0 and result["completed"] == 1
    assert Registration.objects.get(pk=row.pk).state == "CANCELLED"


def test_a_cancel_helper_refuses_a_row_that_is_not_pending_payment_under_its_lock():
    event = _event()
    row = paid(event)  # CONFIRMED: the capture-after-marker helper must not touch it
    event = RegisterableEvent.objects.get(pk=event.pk)
    RegisterableEvent.objects.filter(pk=event.pk).update(state=event.state)
    who = cancel_event(event)
    event.refresh_from_db()
    payer = Account.objects.get(pk=row.participant_id)
    with pytest.raises(RuntimeError, match="PENDING_PAYMENT"):
        cancellation.cancel_paid_after_marker(
            registration=row,
            event=event,
            payer=payer,
            audit_actor=who,
            instant=event.cancelled_at,
            correlation_id=uuid.uuid4(),
        )
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"


def test_the_completion_is_stamped_from_the_database_clock_never_before_the_marker():
    event = _event()
    paid(event)
    cancel_event(event)
    event_cancellation.run()
    event.refresh_from_db()
    assert event.cancellation_completed_at >= event.cancelled_at


def test_the_completion_audit_counts_only_this_cancellations_own_reversals():
    event = _event()
    early = paid(event)
    from tests.registrations.cancel_world import admin as make_admin

    cancellation.cancel_registration(
        early.ref, {"reason": "Earlier."}, actor=make_admin(), correlation_id=uuid.uuid4()
    )
    late = paid(event)
    cancel_event(event)
    event_cancellation.run()
    done = AuditLog.objects.get(action="config.event_cancellation_completed")
    assert done.metadata["cancelled"] == 1 and done.metadata["coins_reversed"] == 50
    assert Registration.objects.get(pk=late.pk).state == "CANCELLED"
