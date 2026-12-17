# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Slice 4.6d2 concurrency races R9-R15 (plan §13): roster_lock, post-lock capture, team interventions,
leadership transfer, cascade team cancel, coin spend vs lock void, and LIVE vs roster_lock_at edit."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import transaction
from django.db.backends.signals import connection_created
from django.db.models.functions import Now
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.core.errors import ApiError
from apps.events import lifecycle as event_lifecycle
from apps.events import locks as event_locks
from apps.events import service as event_service
from apps.events.models import EventState, RegisterableEvent
from apps.ledger import engine
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from apps.registrations import (
    event_cancellation,
    intervention,
    invitations,
    locks,
    reevaluation,
    roster,
    roster_lock,
)
from apps.registrations.models import RegistrationOrder, Team
from tests_committed.race import committed, pause_race
from tests_committed.test_registration_races import scalar
from tests_committed.test_team_confirmation_races import capture, clean, pay, rewards, team_order
from tests_committed.test_team_races import (  # noqa: F401
    _BASELINE,
    _baseline,
    _team_on,
    person,
    respond,
    sap_of,
    slot_ref,
    team_checkout,
    team_event,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-TEAM-42", "FR-TEAM-44", "FR-REG-36", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _world():
    sim.reset()

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)
    sim.reset()


def _admin_pk() -> int:
    def make():
        from tests.accounts.auth_api import account

        return account(role=Role.ADMIN).pk

    return committed(make)


def _pass_lock(event_pk: int) -> None:
    """The roster locks now, on the database clock: what was done before this call was done before lock."""
    committed(lambda: RegisterableEvent.objects.filter(pk=event_pk).update(roster_lock_at=Now()))


def _real_pay(leader: int, order_ref: str) -> Payment:
    payment = pay(leader, order_ref)
    status = committed(capture(payment))
    assert status == 200
    return payment


def test_r9_roster_lock_vs_invitation_accept_serializes_cleanly(monkeypatch, observer):
    event_pk, leader, (m0,), order_ref = team_order(1, accepted=0, reward=20, min_team_size=2)
    _real_pay(leader, order_ref)
    _pass_lock(event_pk)
    m0_slot = slot_ref(leader, account=m0)

    results = pause_race(
        monkeypatch,
        observer,
        roster_lock.run,
        respond(invitations.accept, m0, m0_slot),
        owner=roster_lock,
        name="after_team_locked",
    )
    assert results["first"][1]["voided_teams"] == 1
    assert results["second"] == ("ok", ("refused", "ROSTER_LOCKED", 409))
    assert (
        scalar(observer, "SELECT places_taken FROM events_registerableevent WHERE id = %s", [event_pk]) == 0
    )
    clean()


def test_r10_roster_lock_skips_while_post_lock_capture_holds_order_and_never_double_voids(
    monkeypatch, observer
):
    event_pk, leader, (m0,), order_ref = team_order(1, accepted=0, reward=20, min_team_size=2)
    payment = pay(leader, order_ref)
    _pass_lock(event_pk)

    results = pause_race(
        monkeypatch,
        observer,
        capture(payment),
        roster_lock.run,
        owner=locks,
        name="after_order_locked",
        second_blocks=False,
    )
    assert results["first"][1] == 200
    assert results["second"][1]["skipped"] >= 1 or results["second"][1]["voided_teams"] == 0
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_registration WHERE order_id = "
            "(SELECT id FROM registrations_registrationorder WHERE ref = %s) AND state = 'VOID'",
            [order_ref],
        )
        == 1
    )
    assert (
        scalar(observer, "SELECT places_taken FROM events_registerableevent WHERE id = %s", [event_pk]) == 0
    )
    clean()


def test_r11_two_admins_cancel_one_team_concurrently_cancel_once_and_replay(monkeypatch, observer):
    admin_a, admin_b = _admin_pk(), _admin_pk()
    event_pk, leader, (m0,), order_ref = team_order(1, accepted=1, reward=30, min_team_size=2)
    _real_pay(leader, order_ref)
    team_ref = scalar(
        observer,
        "SELECT t.ref FROM registrations_team t JOIN registrations_registrationorder o ON o.id = t.order_id WHERE o.ref = %s",
        [order_ref],
    )

    def do_cancel(adm_id: int):
        out = intervention.cancel_team(
            team_ref,
            {"reason": "Concurrent team cancel."},
            actor=Account.objects.get(pk=adm_id),
            correlation_id=uuid.uuid4(),
        )
        return out.replayed, out.place_returned

    results = pause_race(
        monkeypatch,
        observer,
        lambda: do_cancel(admin_a),
        lambda: do_cancel(admin_b),
        owner=event_locks,
        name="lock_event",
    )
    assert results["first"][1] == (False, True)
    assert results["second"][1] == (True, False)
    assert (
        scalar(observer, "SELECT places_taken FROM events_registerableevent WHERE id = %s", [event_pk]) == 0
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_reversalrequest WHERE state = 'APPLIED'",
        )
        >= 2
    )
    clean()


def test_r12_remove_member_and_transfer_leader_serialize_without_breaking_leader_invariant(
    monkeypatch, observer
):
    admin = _admin_pk()
    event_pk, leader, (m0, m1), order_ref = team_order(2, accepted=2, reward=0, min_team_size=2)
    _real_pay(leader, order_ref)
    team_ref = scalar(
        observer,
        "SELECT t.ref FROM registrations_team t JOIN registrations_registrationorder o ON o.id = t.order_id WHERE o.ref = %s",
        [order_ref],
    )
    s0 = slot_ref(leader, account=m0)
    s1 = slot_ref(leader, account=m1)

    def do_transfer():
        return intervention.transfer_leader(
            team_ref,
            {"member_id": s1, "reason": "Promote m1."},
            actor=Account.objects.get(pk=admin),
            correlation_id=uuid.uuid4(),
        ).replayed

    def do_remove():
        return intervention.remove_member(
            team_ref,
            s0,
            {"reason": "Drop m0."},
            actor=Account.objects.get(pk=admin),
            correlation_id=uuid.uuid4(),
        ).replayed

    results = pause_race(
        monkeypatch,
        observer,
        do_transfer,
        do_remove,
        owner=locks,
        name="lock_order",
    )
    assert results["first"][1] is False and results["second"][1] is False
    assert (
        scalar(
            observer,
            "SELECT m.state FROM registrations_teammembership m JOIN registrations_team t ON t.id = m.team_id "
            "WHERE t.ref = %s AND m.account_id = t.leader_id",
            [team_ref],
        )
        == "ACCEPTED"
    )
    clean()


def test_r13_event_cascade_skips_while_admin_cancel_team_holds_locks_never_doubles(monkeypatch, observer):
    admin = _admin_pk()
    event_pk, leader, (m0,), order_ref = team_order(1, accepted=1, reward=20, min_team_size=2)
    _real_pay(leader, order_ref)
    team_ref = scalar(
        observer,
        "SELECT t.ref FROM registrations_team t JOIN registrations_registrationorder o ON o.id = t.order_id WHERE o.ref = %s",
        [order_ref],
    )
    committed(
        lambda: RegisterableEvent.objects.filter(pk=event_pk).update(
            cancelled_at=timezone.now(), cancelled_by_id=admin, cancel_reason="Cancelled."
        )
    )

    def direct_cancel():
        with transaction.atomic():
            team = Team.objects.get(ref=team_ref)
            accs = sorted(intervention._team_accounts(team.pk))
            session = engine.lock(participants=accs, actor=engine.Actor.staff(admin, roles={Role.ADMIN}))
            ev = event_locks.lock_event(event_pk)
            locks.lock_order(team.order_id, skip_locked=False)
            order = RegistrationOrder.objects.get(pk=team.order_id)
            locks.after_order_locked()
            return intervention.cancel_team_locked(
                team=team,
                session=session,
                admin=session.actor_account,
                event=ev,
                order=order,
                reason="Direct",
                instant=timezone.now(),
                correlation_id=uuid.uuid4(),
                cause="DIRECT",
            )

    results = pause_race(
        monkeypatch,
        observer,
        direct_cancel,
        event_cancellation.run,
        owner=locks,
        name="after_order_locked",
        second_blocks=False,
    )
    assert results["first"][1][1] is True
    assert results["second"][1]["skipped"] >= 1 or results["second"][1]["completed"] == 1
    after = committed(event_cancellation.run)
    assert after["completed"] in (0, 1)
    assert (
        scalar(observer, "SELECT places_taken FROM events_registerableevent WHERE id = %s", [event_pk]) == 0
    )
    clean()


def test_r14_roster_lock_void_against_member_spend_clamps_and_records_shortfall(monkeypatch, observer):
    from apps.ledger import locks as ledger_locks

    ev2_pk, l2, (a0, a1), ord2_ref = team_order(2, accepted=2, reward=30, min_team_size=3)
    _real_pay(l2, ord2_ref)
    a0_slot = slot_ref(l2, account=a0)
    team_ref = scalar(
        observer,
        "SELECT t.ref FROM registrations_team t JOIN registrations_registrationorder o ON o.id = t.order_id WHERE o.ref = %s",
        [ord2_ref],
    )
    committed(
        lambda: roster.remove(
            leader_id=l2,
            team_ref=team_ref,
            member_ref=a0_slot,
            correlation_id=uuid.uuid4(),
        )
    )
    _pass_lock(ev2_pk)
    l2_reg = scalar(
        observer,
        "SELECT ref FROM registrations_registration WHERE team_id = "
        "(SELECT id FROM registrations_team WHERE ref = %s) AND participant_id = %s",
        [team_ref, l2],
    )

    def spend_coins():
        with transaction.atomic():
            session = engine.lock(participants=[l2], actor=engine.Actor.system())
            session.debit(
                participant=l2,
                type=EntryType.CHALLENGE_ACCEPT_FEE,
                amount=6,
                source=Source("probe", f"s{uuid.uuid4().hex[:8]}"),
                correlation_id=uuid.uuid4(),
            )
        return "spent"

    # Spend holds l2's balance row; roster_lock skips non-blocking, then next run clamps & records shortfall.
    results = pause_race(
        monkeypatch,
        observer,
        spend_coins,
        roster_lock.run,
        owner=ledger_locks,
        name="after_balances_locked",
        second_blocks=False,
    )
    assert results["first"][1] == "spent" and results["second"][1]["skipped"] >= 1
    after = committed(roster_lock.run)
    assert after["voided_teams"] == 1
    req = observer.execute(
        "SELECT e.amount, e.balance_effect, e.shortfall FROM ledger_reversalrequest q "
        "JOIN ledger_ledgerentry e ON e.id = q.applied_entry_id WHERE q.request_key = %s",
        [roster_lock.void_request_key(l2_reg)],
    ).fetchone()
    assert req == (10, -4, 6)
    assert scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [l2]) == 0
    clean()


def test_r15_live_transition_and_roster_lock_edit_serialize_under_event_lock(monkeypatch, observer):
    admin = _admin_pk()
    now = timezone.now()
    ev_pk, _slug = team_event(
        state=EventState.REGISTRATION_CLOSED.value,
        roster_lock_at=now - timedelta(minutes=2),
        min_team_size=2,
        max_team_size=4,
    )

    def go_live():
        return event_lifecycle.transition(
            ev_pk,
            EventState.LIVE.value,
            expected_state=EventState.REGISTRATION_CLOSED.value,
            actor=Account.objects.get(pk=admin),
            reason="Open event",
            correlation_id=uuid.uuid4(),
        ).state

    def edit_lock():
        ev = RegisterableEvent.objects.get(pk=ev_pk)
        event_service.update_event(
            ev_pk,
            {"roster_lock_at": (now + timedelta(hours=1)).isoformat()},
            version=ev.version,
            actor=Account.objects.get(pk=admin),
            correlation_id=uuid.uuid4(),
        )
        return "edited"

    results = pause_race(
        monkeypatch,
        observer,
        go_live,
        edit_lock,
        owner=event_locks,
        name="lock_event",
    )
    assert results["first"] == ("ok", EventState.LIVE.value)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    clean()


# --- Owner decisions 7 and 8: a team complete at lock confirms, once, whichever side holds the locks ---------


def _complete_team_after_lock():
    event_pk, leader, (m0,), order_ref = team_order(1, accepted=1, reward=21, min_team_size=2)
    payment = pay(leader, order_ref)
    _pass_lock(event_pk)
    return event_pk, payment, order_ref


def _assert_confirmed_once(observer, event_pk: int, order_ref: str) -> None:
    states = observer.execute(
        "SELECT g.state FROM registrations_registration g JOIN registrations_registrationorder o "
        "ON o.id = g.order_id WHERE o.ref = %s",
        [order_ref],
    ).fetchall()
    assert states == [("CONFIRMED",), ("CONFIRMED",)]
    assert sorted(amount for _, amount in rewards(observer, order_ref)) == [10, 11]
    assert (
        scalar(observer, "SELECT places_taken FROM events_registerableevent WHERE id = %s", [event_pk]) == 1
    )
    clean()


def test_the_lock_job_skips_while_a_post_lock_capture_confirms_a_complete_team(monkeypatch, observer):
    event_pk, payment, order_ref = _complete_team_after_lock()
    results = pause_race(
        monkeypatch,
        observer,
        capture(payment),
        roster_lock.run,
        owner=locks,
        name="after_order_locked",
        second_blocks=False,
    )
    assert results["first"][1] == 200 and results["second"][1]["voided_teams"] == 0
    committed(roster_lock.run)
    _assert_confirmed_once(observer, event_pk, order_ref)


def test_a_post_lock_capture_waits_for_the_lock_job_and_then_confirms_the_complete_team(
    monkeypatch, observer
):
    event_pk, payment, order_ref = _complete_team_after_lock()
    results = pause_race(
        monkeypatch,
        observer,
        roster_lock.run,
        capture(payment),
        owner=roster_lock,
        name="after_team_locked",
    )
    assert results["first"][1]["voided_teams"] == 0 and results["second"][1] == 200
    _assert_confirmed_once(observer, event_pk, order_ref)


def test_the_lock_job_and_the_reevaluation_job_confirm_a_waiting_complete_team_only_once(
    monkeypatch, observer
):
    event_pk, leader, (m0,), order_ref = team_order(1, accepted=1, reward=21, min_team_size=2)
    committed(lambda: Account.objects.filter(pk=m0).update(state="SUSPENDED"))
    _real_pay(leader, order_ref)
    committed(lambda: Account.objects.filter(pk=m0).update(state="ACTIVE"))
    _pass_lock(event_pk)
    results = pause_race(
        monkeypatch,
        observer,
        roster_lock.run,
        reevaluation.run,
        owner=roster_lock,
        name="after_team_locked",
        second_blocks=False,
    )
    assert results["first"][1]["confirmed_teams"] >= 1 and results["second"][1]["errors"] == 0
    _assert_confirmed_once(observer, event_pk, order_ref)


# --- Completeness is as of the lock: an Admin's removal after it cannot complete a team, in either order ------


@pytest.mark.parametrize("removal_first", [True, False])
def test_an_admin_removing_an_unanswered_invitation_after_lock_never_lets_the_job_confirm(
    monkeypatch, observer, removal_first
):
    admin = _admin_pk()
    event_pk, leader, (m0, m1), order_ref = team_order(2, accepted=1, reward=20, min_team_size=2)
    _real_pay(leader, order_ref)
    team_ref = scalar(
        observer,
        "SELECT t.ref FROM registrations_team t JOIN registrations_registrationorder o ON o.id = t.order_id "
        "WHERE o.ref = %s",
        [order_ref],
    )
    unanswered = slot_ref(leader, account=m1)
    _pass_lock(event_pk)

    def do_remove():
        try:
            intervention.remove_member(
                team_ref,
                unanswered,
                {"reason": "Removed after lock."},
                actor=Account.objects.get(pk=admin),
                correlation_id=uuid.uuid4(),
            )
        except ApiError as refused:
            return refused.status
        return 200

    if removal_first:  # the job cannot lock the order the Admin holds; it runs again
        results = pause_race(
            monkeypatch,
            observer,
            do_remove,
            roster_lock.run,
            owner=locks,
            name="lock_order",
            second_blocks=False,
        )
        assert results["first"][1] == 200 and results["second"][1]["confirmed_teams"] == 0
        committed(roster_lock.run)
    else:  # the Admin waits for the job, which has expired the invitation and voided the team
        results = pause_race(
            monkeypatch, observer, roster_lock.run, do_remove, owner=roster_lock, name="after_team_locked"
        )
        assert results["first"][1]["voided_teams"] == 1 and results["second"][1] == 409

    states = observer.execute(
        "SELECT DISTINCT g.state FROM registrations_registration g JOIN registrations_registrationorder o "
        "ON o.id = g.order_id WHERE o.ref = %s",
        [order_ref],
    ).fetchall()
    assert states == [("VOID",)]
    assert rewards(observer, order_ref) == []
    assert (
        scalar(observer, "SELECT places_taken FROM events_registerableevent WHERE id = %s", [event_pk]) == 0
    )
    clean()
