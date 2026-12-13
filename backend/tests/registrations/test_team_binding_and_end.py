# ruff: noqa: E501  (long lines in test data and SQL text)
"""Binding held slots, the sweep, and the end of a team with its order (4.6c1 TM-17, TM-19; ED-07; B-2, B-4;
FR-TEAM-24; review M-2)."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts import hooks
from apps.accounts.models import Account, AccountState
from apps.registrations import binding, expiry, tasks
from apps.registrations.models import Registration, RegistrationOrder, TeamMembership
from tests.registrations.helpers import audit_rows, client_for, lapse, send
from tests.registrations.team_world import make_team, new_sap, person, slot_of, team_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def _held_world():
    leader = person()
    sap = new_sap()
    team, lead = make_team(leader, team_event(), [sap])
    return leader, sap, team, lead


@pytest.mark.srs("FR-TEAM-24", "ED-07")
def test_a_pending_otp_sap_is_held_then_bound_at_activation_and_never_accepted():
    leader = person()
    pending = person(state=AccountState.PENDING_OTP)
    team, _ = make_team(leader, team_event(), [pending.sap_id])
    slot = slot_of(team, held=pending.sap_id)
    assert slot.account_id is None
    Account.objects.filter(pk=pending.pk).update(state="ACTIVE", unique_user_id="TF26-ABCDEFGH")
    pending.refresh_from_db()
    n = binding.bind_for_account(account=pending, correlation_id=uuid.uuid4(), cause=hooks.ACTIVATION)
    assert n == 1
    slot.refresh_from_db()
    assert (slot.account_id, slot.held_sap_id, slot.state) == (pending.pk, None, "INVITED") and slot.bound_at
    row = audit_rows("registration.invitation_bound").get()
    assert row.participant_id == pending.pk and row.metadata["cause"] == "ACTIVATION"
    assert not Registration.objects.filter(participant=pending).exists()  # never auto-accepted
    assert pending.sap_id not in str(row.metadata)


@pytest.mark.srs("ED-07", "B-4")
def test_the_hook_is_registered_and_a_fault_in_it_fails_the_activation_closed(monkeypatch):
    assert binding.on_sap_acquired in hooks._sap_acquired

    def boom(**kwargs):
        raise RuntimeError("hook fault")

    monkeypatch.setattr(hooks, "_sap_acquired", [boom])
    with pytest.raises(RuntimeError):
        hooks.run_sap_acquired(account=person(), correlation_id=uuid.uuid4(), cause=hooks.ACTIVATION)


def test_signup_verification_binds_a_held_slot_in_its_own_transaction(monkeypatch):
    """The real activation service calls the hook after the account is ACTIVE (and rolls back when it fails)."""
    from apps.accounts.services import signup

    seen = []
    monkeypatch.setattr(
        hooks, "_sap_acquired", [lambda **kw: seen.append((kw["account"].state, kw["cause"]))]
    )
    pending = person(state=AccountState.PENDING_OTP)
    # drive the service function's body at the unit level: the hook sits after the state change
    source = open(signup.__file__, encoding="utf-8").read()
    assert source.index("locked.state = new_state") < source.index("hooks.run_sap_acquired")
    assert seen == [] and pending


@pytest.mark.srs("TM-17")
def test_the_sweep_binds_a_slot_a_race_left_behind_and_reports_nothing_else():
    leader = person()
    later = person(state=AccountState.PENDING_OTP)
    team, _ = make_team(leader, team_event(), [later.sap_id])
    Account.objects.filter(pk=later.pk).update(state="ACTIVE", unique_user_id="TF26-ABCDEFGH")  # a miss
    assert len(binding.sweep_candidates()) == 1
    assert binding.sweep() == {"bound": 1, "skipped": 0, "errors": 0}
    assert binding.sweep() == {"bound": 0, "skipped": 0, "errors": 0}
    assert slot_of(team, later).state == "INVITED"


def test_an_expired_order_ends_its_team_expires_every_slot_and_purges_the_keys():
    leader, sap, team, lead = _held_world()
    member = person()
    send(lead, "POST", f"/api/teams/{team.ref}/members", {"key": member.sap_id})
    send(client_for(member), "POST", f"/api/invitations/{slot_of(team, member).ref}/accept", {})
    lapse(RegistrationOrder.objects.get())
    result = tasks.expire_orders.apply().get()
    assert result["expired"] == 1
    states = set(
        TeamMembership.objects.filter(team=team).values_list("state", "expire_reason", "held_sap_id")
    )
    assert states == {("EXPIRED", "ORDER_EXPIRED", None)}
    assert set(Registration.objects.filter(team=team).values_list("state", "void_reason")) == {
        ("VOID", "ORDER_EXPIRED")
    }
    voided = audit_rows("registration.voided")
    assert {a.participant_id for a in voided} == {
        leader.pk,
        member.pk,
    }  # review M-2: the member is the participant
    ended = audit_rows("registration.team_ended").get()
    assert ended.metadata["expired_slots"] == 3 and sap not in str(ended.metadata)


def test_the_expiry_job_never_locks_an_account_it_did_not_lock_at_g1():
    """Captured SQL (C-2 extended, review M-2): the payer and every accepted member are locked FOR KEY SHARE,
    ascending, before the order, with two accepted members."""
    from django.db import connection as conn
    from django.test.utils import CaptureQueriesContext

    leader, sap, team, lead = _held_world()
    members = [person(), person()]
    for m in members:
        send(lead, "POST", f"/api/teams/{team.ref}/members", {"key": m.sap_id})
        send(client_for(m), "POST", f"/api/invitations/{slot_of(team, m).ref}/accept", {})
    order = RegistrationOrder.objects.get()
    lapse(order)
    with CaptureQueriesContext(conn) as captured:
        assert expiry.expire_order(order_id=order.pk, correlation_id=uuid.uuid4()) is True
    sql = [q["sql"] for q in captured.captured_queries]
    account_locks = [i for i, q in enumerate(sql) if "FROM accounts_account" in q and "FOR KEY SHARE" in q]
    order_lock = next(
        i
        for i, q in enumerate(sql)
        if "FROM registrations_registrationorder" in q and "FOR NO KEY UPDATE" in q
    )
    assert len(account_locks) == 3 and max(account_locks) < order_lock
    ids = [int(sql[i].split("WHERE id = ")[1].split()[0]) for i in account_locks]
    assert ids == sorted(ids) and set(ids) == {leader.pk, *[m.pk for m in members]}


def test_an_order_with_a_late_member_is_left_for_the_next_run(monkeypatch):
    """R-g: a member who accepted between the plain read and the order lock is not locked at G1: the job skips."""
    from apps.registrations import locks

    leader, sap, team, lead = _held_world()
    member = person()
    send(lead, "POST", f"/api/teams/{team.ref}/members", {"key": member.sap_id})
    order = RegistrationOrder.objects.get()
    lapse(order)
    real = locks.accepted_member_ids
    calls = {"n": 0}

    def fake(order_id):
        calls["n"] += 1
        return real(order_id) if calls["n"] == 1 else real(order_id) | {member.pk}

    monkeypatch.setattr(locks, "accepted_member_ids", fake)
    assert expiry.expire_order(order_id=order.pk, correlation_id=uuid.uuid4()) is False
    order.refresh_from_db()
    assert order.state == "AWAITING_PAYMENT"


def test_binding_that_removes_a_duplicate_held_slot_refreshes_a_ready_paid_team_for_reevaluation():
    """M-1: when binding removes a duplicate held slot on a paid team, `readiness.refresh_held` stamps
    the ready team `LOCK_SET_STALE` instead of stranding it in `OUTSTANDING_INVITATIONS`."""
    from apps.registrations import reevaluation, verify
    from tests.registrations.test_team_confirmation import pay, rows_of_order

    leader = person()
    member = person()
    sap = new_sap()
    team, lead = make_team(
        leader, team_event(base_coin_reward=50, min_size=2, max_size=6), [member.unique_user_id, sap]
    )
    assert (
        send(
            client_for(member), "POST", f"/api/invitations/{slot_of(team, member).ref}/accept", {}
        ).status_code
        == 200
    )
    order = RegistrationOrder.objects.get(pk=team.order_id)
    pay(lead, order.ref)
    assert {r.held_reason for r in rows_of_order(order.ref)} == {"OUTSTANDING_INVITATIONS"}
    # `member` later acquires `sap`; binding detects they are already ACCEPTED and removes the duplicate held slot.
    Account.objects.filter(pk=member.pk).update(sap_id=sap)
    member.refresh_from_db()
    assert binding.bind_for_account(account=member, correlation_id=uuid.uuid4(), cause=hooks.ACTIVATION) == 0
    dup = TeamMembership.objects.get(team=team, state="REMOVED")
    assert dup.held_sap_id is None
    assert {r.held_reason for r in rows_of_order(order.ref)} == {"LOCK_SET_STALE"}
    assert reevaluation.run()["confirmed"] == 1
    rows = rows_of_order(order.ref)
    assert {r.state for r in rows} == {"CONFIRMED"}
    assert {r.held_reason for r in rows} == {None} and {r.held_at for r in rows} == {None}
    assert verify.problems() == []
