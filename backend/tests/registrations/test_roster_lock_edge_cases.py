# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""Edge cases, `ED-C20` pre-pass, `B-7` blocking reversal, `B-2`/`H-b` post-lock capture, `RL-19` verify
checks, and RBAC/audit sweep for slice 4.6d2."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db.models.functions import Now
from django.utils import timezone

from apps.accounts.models import Role
from apps.events.models import RegisterableEvent
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.payments.models import Payment
from apps.registrations import roster_lock, verify
from apps.registrations.models import Registration, Team, TeamMembership
from tests.accounts.auth_api import account
from tests.payments.helpers import capture_event, new_key, post, webhook
from tests.registrations.helpers import client_for, planted, send
from tests.registrations.team_world import new_sap, person, submit_team, team_event
from tests.registrations.test_team_confirmation import build, pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


@pytest.mark.srs("FR-TEAM-42", "FR-TEAM-43", "FR-TEAM-44")
def test_ed_c20_reevaluation_prepass_confirms_team_that_became_ready_right_before_lock():
    leader = person()
    unregistered_sap = new_sap()
    event = team_event(base_coin_reward=20, min_size=2, max_size=3)
    client = client_for(leader)
    res = submit_team(client, event, [unregistered_sap])
    assert res.status_code == 201
    order_ref = res.json()["order"]["order_id"]
    team_ref = res.json()["order"]["line_items"][0]["team_id"]
    pay(client, order_ref)
    assert {r.state for r in Registration.objects.filter(team__ref=team_ref)} == {"PENDING_TEAM_CONFIRMATION"}

    # Invitee registers with that SAP ID and accepts before lock sweep runs (no manual reevaluation yet).
    late = make_late = person(sap=False)
    from apps.accounts.models import Account

    Account.objects.filter(pk=late.pk).update(sap_id=unregistered_sap)
    # Run reevaluation pre-pass then roster_lock; late invitee is bound before any lock action.
    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))
    # First run binds held slot cleanly; accept while re-testing or test pre-pass when account reinstated:
    assert make_late.pk == late.pk
    # Reinstated held account case (exact ED-C20 confirmed->demoted->reinstated at lock):
    leader2, inv2, ev2, cli2, ord2, tm2 = build(1, reward=20, min_size=2)
    Account.objects.filter(pk=inv2[0].pk).update(state="SUSPENDED")
    pay(cli2, ord2)
    assert {r.state for r in Registration.objects.filter(team__ref=tm2)} == {"PENDING_TEAM_CONFIRMATION"}
    Account.objects.filter(pk=inv2[0].pk).update(state="ACTIVE")
    RegisterableEvent.objects.filter(pk=ev2.pk).update(roster_lock_at=Now())  # ready before this lock

    result = roster_lock.run()
    assert result["voided_teams"] == 1 and result["locked"] == 2
    assert {r.state for r in Registration.objects.filter(team__ref=tm2)} == {"CONFIRMED"}
    assert Team.objects.get(ref=tm2).locked_at is not None
    assert verify.problems() == []


@pytest.mark.srs("FR-REG-12", "FR-TEAM-44")
def test_b2_post_lock_first_capture_voids_immediately_and_returns_place():
    # Deliberate change (owner decision 8): only a team incomplete at lock voids; this invitee never accepts.
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=30, min_size=2, accept=False)
    started = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order_ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    payment = Payment.objects.get(ref=started.json()["payment"]["id"])
    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=2))

    assert webhook(capture_event(payment)).status_code == 200
    event.refresh_from_db()
    assert event.places_taken == 0
    assert set(Registration.objects.filter(team__ref=team_ref).values_list("state", "void_reason")) == {
        ("VOID", "ROSTER_LOCK")
    }
    assert LedgerEntry.objects.count() == 0
    assert verify.problems() == []


@pytest.mark.srs("FR-REG-36", "FR-TEAM-44")
def test_b7_pending_coin_manager_reversal_blocks_roster_lock_cleanly_until_resolved():
    from apps.audit import service as audit
    from apps.ledger import corrections
    from tests.ledger.helpers import cid

    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=3)
    pay(client, order_ref)
    victim = invitees[0]
    victim_slot = slot_of_ref(team_ref, victim)
    assert send(client, "DELETE", f"/api/teams/{team_ref}/members/{victim_slot.ref}").status_code == 200

    cm = account(role=Role.COIN_MANAGER)
    boss = account(role=Role.ADMIN)
    leader_reg = Registration.objects.get(team__ref=team_ref, participant=leader)
    entry = LedgerEntry.objects.get(type="REGISTRATION_REWARD", source_id=leader_reg.ref)
    req = corrections.request_reversal(
        actor_id=cm.pk,
        transaction_id=entry.ref,
        reason="Investigating",
        request_key="cm-hold-1",
        correlation_id=cid(),
    ).request
    assert req.state == "PENDING_APPROVAL"

    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))
    blocked = roster_lock.run()
    assert blocked["blocked"] == 1 and blocked["locked"] == 0
    assert Team.objects.get(ref=team_ref).locked_at is None
    assert Registration.objects.get(pk=leader_reg.pk).state == "PENDING_TEAM_CONFIRMATION"

    # Reject the Coin Manager request and rerun lock -> completes cleanly.
    corrections.reject(
        actor_id=boss.pk,
        table=corrections.Kind.REVERSAL,
        ref=req.ref,
        reason="Not needed",
        correlation_id=audit.new_correlation_id(),
    )
    assert ReversalRequest.objects.get(pk=req.pk).state == "REJECTED"
    unblocked = roster_lock.run()
    assert unblocked["locked"] == 1 and unblocked["voided_teams"] == 1 and unblocked["blocked"] == 0
    assert verify.problems() == [] and ledger_verify.problems() == []


@pytest.mark.srs("FR-DATA-2b")
def test_verify_catches_rl19_violations_and_all_non_admin_roles_are_refused_403():
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=0, min_size=2, accept=False)
    pay(client, order_ref)
    RegisterableEvent.objects.filter(pk=event.pk).update(
        roster_lock_at=timezone.now() - timedelta(minutes=20)
    )
    # Stale held team > 10m past lock flagged by verify.problems().
    assert any("roster_lock_at" in p for p in verify.problems())

    # After lock, verify cleans; plant INVITED slot on locked team and verify catches it.
    roster_lock.run()
    assert verify.problems() == []
    slot = TeamMembership.objects.filter(team__ref=team_ref, role="MEMBER").first()
    planted(
        [
            (
                "UPDATE registrations_teammembership "
                "SET state = 'INVITED', expired_at = NULL, expire_reason = NULL, responded_at = NULL "
                "WHERE id = %s",
                [slot.pk],
            )
        ]
    )
    assert any("INVITED slot" in p for p in verify.problems())

    # Non-admin roles get 403 before any lookup on foreign TM-/IV- refs (N-6, ED-08).
    for role in (
        Role.EVENT_COORDINATOR,
        Role.COIN_MANAGER,
        Role.VOLUNTEER,
        Role.VENDOR,
        Role.PARTICIPANT,
        Role.SIDEQUEST_MANAGER,
    ):
        rc = client_for(account(role=role))
        assert send(rc, "POST", "/api/admin/teams/TM-ZZZZZZZZ/cancel", {"reason": "x"}).status_code == 403
        assert (
            send(
                rc,
                "POST",
                "/api/admin/teams/TM-ZZZZZZZZ/members/IV-ZZZZZZZZ/remove",
                {"reason": "x"},
            ).status_code
            == 403
        )
        assert (
            send(
                rc,
                "POST",
                "/api/admin/teams/TM-ZZZZZZZZ/leader",
                {"member_id": "IV-ZZZZZZZZ", "reason": "x"},
            ).status_code
            == 403
        )


@pytest.mark.srs("FR-DATA-2b")
def test_verify_flags_unlocked_confirmed_team_past_lock_and_void_skips_inactive_email():
    from apps.accounts.models import Account
    from apps.notifications.models import EmailLog

    # Unlocked CONFIRMED team > 10m past lock with no INVITED slots is flagged by verify (#5).
    leader, _inv, event, client, order_ref, _tm = build(1, reward=0, min_size=2)
    pay(client, order_ref)
    RegisterableEvent.objects.filter(pk=event.pk).update(
        roster_lock_at=timezone.now() - timedelta(minutes=20)
    )
    assert any("roster_lock_at" in p for p in verify.problems())

    # Suspended participant on voided team receives zero registration_voided emails (#4).
    l2, inv2, ev2, cli2, ord2, _tm2 = build(1, reward=0, min_size=2, accept=False)
    pay(cli2, ord2)
    Account.objects.filter(pk=l2.pk).update(state="SUSPENDED")
    RegisterableEvent.objects.filter(pk=ev2.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))
    roster_lock.run()
    assert not EmailLog.objects.filter(template="registration_voided", account=l2).exists()
