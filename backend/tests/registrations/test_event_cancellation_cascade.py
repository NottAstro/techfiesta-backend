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


def test_a_team_events_rows_are_cancelled_as_a_unit_returning_place_and_reversing_coins(team_on):
    from apps.registrations.models import Team, TeamMembership
    from tests.registrations.test_team_confirmation import build, pay

    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=2)
    pay(client, order_ref)
    cancel_event(event)
    result = event_cancellation.run()
    assert result["cancelled"] == 3 and result["blocked"] == 0 and result["completed"] == 1
    assert {r.state for r in Registration.objects.filter(team__ref=team_ref)} == {"CANCELLED"}
    assert set(TeamMembership.objects.filter(team__ref=team_ref).values_list("state", "expire_reason")) == {
        ("EXPIRED", "TEAM_CANCELLED")
    }
    event.refresh_from_db()
    assert event.places_taken == 0 and event.cancellation_completed_at is not None
    assert ReversalRequest.objects.filter(state="APPLIED").count() == 3
    assert LedgerEntry.objects.filter(type="REVERSAL").count() == 3
    assert AuditLog.objects.filter(action="registration.team_cancelled", target_id=team_ref).count() == 1
    assert Team.objects.filter(ref=team_ref).exists()
    assert verify.problems() == [] and ledger_verify.problems() == []
    _clean()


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


def test_a_team_unit_spends_one_unit_from_the_cascade_budget(team_on):
    from tests.registrations.test_team_confirmation import build, pay

    leader, invitees, team, client, order_ref, _team_ref = build(1, reward=20, min_size=2)
    pay(client, order_ref)
    cancel_event(team)
    solo = _event()
    row = paid(solo)
    cancel_event(solo)
    result = event_cancellation.run(limit=1)
    assert result["cancelled"] == 2 and result["blocked"] == 0
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"
    _clean()


@pytest.mark.srs("FR-REG-35", scope="infrastructure")
def test_the_direct_cancel_without_scope_team_refuses_a_team_events_row_with_team_details(team_on):
    from apps.core.errors import ApiError
    from tests.registrations.test_team_confirmation import build, pay

    leader, invitees, team, client, order_ref, team_ref = build(1, reward=0, min_size=2)
    pay(client, order_ref)
    row = Registration.objects.get(team__ref=team_ref, participant=leader)
    with pytest.raises(ApiError) as refused:
        cancellation.cancel_registration(
            row.ref, {"reason": REASON}, actor=admin(), correlation_id=uuid.uuid4()
        )
    msg = refused.value.errors["registration"]
    assert refused.value.status == 409 and team_ref in msg and "2 live members" in msg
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


def test_completion_ignores_unrelated_reversal_requests_sharing_the_request_key():
    """Medium #1: unrelated PENDING_APPROVAL/REJECTED/CANCELLED or APPLIED requests with key reg-cancel-<ref>
    neither crash `_complete` (NULL applied_entry) nor inflate the completion audit totals."""
    from apps.ledger.types import EntryType
    from tests.ledger.correction_helpers import cancel as cancel_request
    from tests.ledger.correction_helpers import manager, reject, reverse
    from tests.ledger.helpers import cid, credit, posting, src

    event = _event()
    row = paid(event)
    with posting([row.participant]) as session:
        session.debit(
            participant=row.participant.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=10,
            source=src(),
            correlation_id=cid(),
        )
    shared_key = cancellation.request_key(row.ref)
    bystander_a = make_participant()
    bystander_b = make_participant()
    bystander_c = make_participant()
    bystander_d = make_participant()
    entry_pending = credit(bystander_a, 100, EntryType.QUEST_REWARD)
    entry_rejected = credit(bystander_b, 100, EntryType.QUEST_REWARD)
    entry_cancelled = credit(bystander_c, 100, EntryType.QUEST_REWARD)
    entry_applied = credit(bystander_d, 200, EntryType.QUEST_REWARD)

    cm_pending, cm_rejected, cm_cancelled = manager(), manager(), manager()
    other_admin = admin()
    reverse(cm_pending, entry_pending.ref, key=shared_key)
    rejected = reverse(cm_rejected, entry_rejected.ref, key=shared_key).request
    reject(other_admin, rejected)
    withdrawn = reverse(cm_cancelled, entry_cancelled.ref, key=shared_key).request
    cancel_request(cm_cancelled, withdrawn)
    reverse(other_admin, entry_applied.ref, key=shared_key)  # APPLIED on an unrelated entry

    cancel_event(event)
    result = event_cancellation.run()
    assert result["cancelled"] == 1 and result["completed"] == 1 and result["errors"] == 0
    event.refresh_from_db()
    assert event.cancellation_completed_at is not None
    done = AuditLog.objects.get(action="config.event_cancellation_completed")
    assert done.metadata["cancelled"] == 1
    assert done.metadata["coins_reversed"] == 40
    assert done.metadata["shortfall_total"] == 10
    _clean()


def test_acquire_confirm_locks_cancelled_by_in_sorted_g1_order_before_g3_g8_g12():
    """Low #3: when an order's event has `cancelled_at` set, `acquire_confirm` includes `cancelled_by_id`
    in the sorted G1 account lock pass before G3/G8/G12, avoiding an implicit FK FOR KEY SHARE later."""
    import re

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from apps.payments import reconcile
    from apps.payments.adapters import fake_simulator as sim
    from tests.payments.helpers import deliver

    # 1) Webhook capture (`actor_id=None`, `skip_locked=True`)
    event_a = _event(capacity=2)
    payer_a, payment_a, ref_a = unpaid(event_a)
    who_a = cancel_event(event_a)
    with CaptureQueriesContext(connection) as captured_a:
        assert deliver(payment_a).status_code == 200
    sqls_a = [q["sql"] for q in captured_a.captured_queries]
    account_locks_a = [
        (i, int(m.group(1)))
        for i, s in enumerate(sqls_a)
        if (m := re.search(r"accounts_account WHERE id = (\d+) FOR ", s))
    ]
    assert [pk for _, pk in account_locks_a] == sorted({payer_a.pk, who_a.pk})
    last_g1_a = max(i for i, _ in account_locks_a)
    first_g3_a = min(i for i, s in enumerate(sqls_a) if "ledger_balance" in s and "FOR NO KEY UPDATE" in s)
    g8_a = [i for i, s in enumerate(sqls_a) if "events_registerableevent" in s and "FOR" in s]
    assert g8_a, f"no G8 lock in sqls_a: {sqls_a}"
    first_g8_a = min(g8_a)
    first_g12_a = min(
        i for i, s in enumerate(sqls_a) if "registrations_registrationorder" in s and "FOR" in s
    )
    assert last_g1_a < first_g3_a < first_g8_a < first_g12_a
    assert Registration.objects.get(order__ref=ref_a, event=event_a).state == "CANCELLED"

    # 2) Admin `apply_missed` (`actor_id=helper_admin.pk`, `skip_locked=False`)
    event_b = _event(capacity=2)
    payer_b, payment_b, ref_b = unpaid(event_b)
    who_b = cancel_event(event_b)
    helper_admin = admin()
    sim.capture(gateway_order_id=payment_b.gateway_order_id, gateway_payment_id="pay_missed_cancel")
    with CaptureQueriesContext(connection) as captured_b:
        res = reconcile.apply_missed(
            payment_ref=payment_b.ref,
            actor_id=helper_admin.pk,
            correlation_id=uuid.uuid4(),
            reason="Missed webhook",
        )
        assert res.outcome == "APPLIED"
    sqls_b = [q["sql"] for q in captured_b.captured_queries]
    account_locks_b = [
        (i, int(m.group(1)))
        for i, s in enumerate(sqls_b)
        if (m := re.search(r"accounts_account WHERE id = (\d+) FOR ", s))
    ]
    assert [pk for _, pk in account_locks_b] == sorted({payer_b.pk, who_b.pk, helper_admin.pk})
    last_g1_b = max(i for i, _ in account_locks_b)
    first_g3_b = min(i for i, s in enumerate(sqls_b) if "ledger_balance" in s and "FOR NO KEY UPDATE" in s)
    first_g8_b = min(i for i, s in enumerate(sqls_b) if "events_registerableevent" in s and "FOR" in s)
    first_g12_b = min(
        i for i, s in enumerate(sqls_b) if "registrations_registrationorder" in s and "FOR" in s
    )
    assert last_g1_b < first_g3_b < first_g8_b < first_g12_b
    assert Registration.objects.get(order__ref=ref_b, event=event_b).state == "CANCELLED"
    _clean()


def test_unavailable_admin_actor_with_no_balance_row_skips_without_blocking_retry(monkeypatch):
    """Low #4: a busy Admin actor lock with a missing balance row skips rather than calling `skip_locked=False`."""
    from apps.ledger import engine
    from apps.ledger.models import Balance
    from apps.registrations import locks

    event = make_event(fee=0, capacity=3)
    row = set_confirmed(make_participant(), event)
    RegisterableEvent.objects.filter(pk=event.pk).update(places_taken=1)
    assert not Balance.objects.filter(participant=row.participant).exists()
    who = cancel_event(event)

    real_lock_one = locks._lock_one
    real_engine_lock = engine.lock
    blocking_calls: list[bool] = []

    def busy_admin(table, pk, mode, *, skip_locked):
        if table == Account._meta.db_table and pk == who.pk:
            return False
        return real_lock_one(table, pk, mode, skip_locked=skip_locked)

    def spy_engine_lock(**kwargs):
        blocking_calls.append(kwargs.get("skip_locked", False))
        return real_engine_lock(**kwargs)

    monkeypatch.setattr(locks, "_lock_one", busy_admin)
    monkeypatch.setattr(engine, "lock", spy_engine_lock)
    first = event_cancellation.run()
    assert first == {
        "orders_closed": 0,
        "cancelled": 0,
        "blocked": 0,
        "skipped": 1,
        "completed": 0,
        "errors": 0,
    }
    assert blocking_calls == []
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"

    monkeypatch.undo()
    second = event_cancellation.run()
    assert second["cancelled"] == 1 and second["completed"] == 1
    assert Registration.objects.get(pk=row.pk).state == "CANCELLED"
