# ruff: noqa: S101  (test assertions)
"""Admin team interventions, whole-team cancel, leadership transfer, `scope=TEAM`, and `RL-9` solo refusal
(slice 4.6d2; RL-9, RL-12..RL-15; ED-08, ED-09, ED-35, FR-REG-36 (7), FR-TEAM-38)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.events.models import EventState, RegisterableEvent
from apps.ledger import verify as ledger_verify
from apps.ledger.models import Balance, LedgerEntry, ReversalRequest
from apps.notifications.models import EmailLog
from apps.registrations import selectors, verify
from apps.registrations.models import Registration, Team, TeamMembership
from tests.accounts.auth_api import account
from tests.registrations.helpers import client_for, send
from tests.registrations.test_team_confirmation import build, pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def _admin():
    return account(role=Role.ADMIN)


@pytest.mark.srs("FR-REG-36", "FR-TEAM-38")
def test_admin_remove_member_guards_below_min_leader_payer_and_cancels_above_min():
    admin = _admin()
    admin_client = client_for(admin)
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=2, max_size=4)
    pay(client, order_ref)
    m0, m1 = invitees
    s_leader = slot_of_ref(team_ref, leader)
    s0 = slot_of_ref(team_ref, m0)
    s1 = slot_of_ref(team_ref, m1)

    # Current leader refused with "Transfer leadership first."
    res_l = send(
        admin_client,
        "POST",
        f"/api/admin/teams/{team_ref}/members/{s_leader.ref}/remove",
        {"reason": "Test"},
    )
    assert res_l.status_code == 409 and "Transfer leadership first." in res_l.json()["errors"]["member"]

    # Remove m0 (3 -> 2 accepted >= min 2): succeeds!
    res_ok = send(
        admin_client,
        "POST",
        f"/api/admin/teams/{team_ref}/members/{s0.ref}/remove",
        {"reason": "Ineligible member."},
    )
    assert res_ok.status_code == 200, res_ok.content
    assert res_ok.json()["replayed"] is False
    # ED-07 redaction: no email, mobile, or sap_id anywhere in payload.
    assert not any(k in str(res_ok.json()) for k in ("sap_id", "@", "mobile"))

    reg0 = Registration.objects.get(participant=m0)
    assert (reg0.state, reg0.cancellation_reason) == ("CANCELLED", "Ineligible member.")
    assert ReversalRequest.objects.filter(state="APPLIED").count() == 1
    assert Balance.objects.get(participant=m0).balance == 0
    assert Balance.objects.get(participant=m1).balance == 10
    assert TeamMembership.objects.get(pk=s0.pk).state == "REMOVED"
    assert AuditLog.objects.filter(action="registration.team_member_removed", target_id=s0.ref).count() == 1
    assert EmailLog.objects.filter(template="team_changed_by_admin").count() == 3  # m0 + leader + m1

    # Idempotent replay on already REMOVED member.
    replay = send(
        admin_client,
        "POST",
        f"/api/admin/teams/{team_ref}/members/{s0.ref}/remove",
        {"reason": "Ineligible member."},
    )
    assert replay.status_code == 200 and replay.json()["replayed"] is True

    # Removing m1 now drops confirmed count 2 -> 1 < min 2: refused!
    res_min = send(
        admin_client,
        "POST",
        f"/api/admin/teams/{team_ref}/members/{s1.ref}/remove",
        {"reason": "Drop below min."},
    )
    assert res_min.status_code == 409 and "below the minimum size" in res_min.json()["errors"]["team"]
    assert verify.problems() == [] and ledger_verify.problems() == []


@pytest.mark.srs("FR-TEAM-38")
def test_transfer_leadership_updates_leader_ref_and_protects_founding_payer():
    admin = _admin()
    admin_client = client_for(admin)
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=0, min_size=2, max_size=4)
    pay(client, order_ref)
    m0 = invitees[0]
    s_leader = slot_of_ref(team_ref, leader)
    s0 = slot_of_ref(team_ref, m0)

    # Non-accepted or invited member cannot become leader; transfer to m0 succeeds.
    res = send(
        admin_client,
        "POST",
        f"/api/admin/teams/{team_ref}/leader",
        {"member_id": s0.ref, "reason": "Original leader left."},
    )
    assert res.status_code == 200 and res.json()["replayed"] is False
    assert res.json()["team"]["leader_member_id"] == s0.ref
    team = Team.objects.get(ref=team_ref)
    assert team.leader_id == m0.pk and team.leader_changed_at is not None

    # Idempotent replay.
    again = send(
        admin_client,
        "POST",
        f"/api/admin/teams/{team_ref}/leader",
        {"member_id": s0.ref, "reason": "Original leader left."},
    )
    assert again.status_code == 200 and again.json()["replayed"] is True

    # Now leader != payer: serializer shows order_id ONLY to payer (H-d) and role=LEADER only to m0.
    payer_team = client.get(f"/api/teams/{team_ref}").json()["team"]
    new_leader_team = client_for(m0).get(f"/api/teams/{team_ref}").json()["team"]
    assert "order_id" in payer_team and "order_id" not in new_leader_team
    assert "blocking" not in payer_team and "blocking" in new_leader_team
    assert (
        client_for(m0)
        .get(f"/api/registrations/{Registration.objects.get(participant=m0).ref}")
        .json()["registration"]["team"]["role"]
        == "LEADER"
    )

    # Founding payer still holds capacity_reservation / anchor: removal refused 409 FOUNDING_PAYER_MESSAGE.
    refused_payer = send(
        admin_client,
        "POST",
        f"/api/admin/teams/{team_ref}/members/{s_leader.ref}/remove",
        {"reason": "Remove payer."},
    )
    assert refused_payer.status_code == 409 and "paying member" in refused_payer.json()["errors"]["member"]
    assert (
        AuditLog.objects.filter(action="registration.team_leader_transferred", target_id=team_ref).count()
        == 1
    )
    assert verify.problems() == []


@pytest.mark.srs("FR-REG-35", "FR-REG-36")
def test_team_cancel_and_scope_team_end_whole_team_and_refuse_solo_cancel():
    admin = _admin()
    admin_client = client_for(admin)
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=2, max_size=4)
    pay(client, order_ref)
    reg_ref = Registration.objects.get(participant=invitees[0]).ref

    # Solo cancel without scope=TEAM names team_ref and live count (RL-9).
    solo = send(
        admin_client,
        "POST",
        f"/api/admin/registrations/{reg_ref}/cancel",
        {"reason": "No scope."},
    )
    assert solo.status_code == 409
    assert (
        team_ref in solo.json()["errors"]["registration"]
        and "3 live members" in solo.json()["errors"]["registration"]
    )

    # Cancelling via scope="TEAM" cancels all 3 members cleanly.
    res = send(
        admin_client,
        "POST",
        f"/api/admin/registrations/{reg_ref}/cancel",
        {"reason": "Rule breach.", "scope": "TEAM"},
    )
    assert res.status_code == 200 and res.json()["place_returned"] is True
    assert {r.state for r in Registration.objects.filter(team__ref=team_ref)} == {"CANCELLED"}
    assert LedgerEntry.objects.filter(type="REVERSAL").count() == 3
    event.refresh_from_db()
    assert event.places_taken == 0

    # Idempotent replay via direct team endpoint with same reason; 409 with different reason.
    rep = send(admin_client, "POST", f"/api/admin/teams/{team_ref}/cancel", {"reason": "Rule breach."})
    assert rep.status_code == 200 and rep.json()["replayed"] is True
    diff = send(admin_client, "POST", f"/api/admin/teams/{team_ref}/cancel", {"reason": "Other reason."})
    assert diff.status_code == 409
    assert verify.problems() == [] and ledger_verify.problems() == []


@pytest.mark.srs("FR-TEAM-38")
def test_interventions_are_refused_once_event_reaches_results_pending():
    admin = _admin()
    admin_client = client_for(admin)
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=0, min_size=2, max_size=4)
    pay(client, order_ref)
    RegisterableEvent.objects.filter(pk=event.pk).update(
        state=EventState.RESULTS_PENDING.value,
        roster_lock_at=timezone.now() - timedelta(minutes=1),
    )
    s0 = slot_of_ref(team_ref, invitees[0])
    assert (
        send(
            admin_client, "POST", f"/api/admin/teams/{team_ref}/members/{s0.ref}/remove", {"reason": "Late."}
        ).status_code
        == 409
    )
    assert (
        send(
            admin_client,
            "POST",
            f"/api/admin/teams/{team_ref}/leader",
            {"member_id": s0.ref, "reason": "Late."},
        ).status_code
        == 409
    )
    assert (
        send(admin_client, "POST", f"/api/admin/teams/{team_ref}/cancel", {"reason": "Late."}).status_code
        == 409
    )


@pytest.mark.srs("FR-TEAM-38")
def test_transferred_leader_cannot_remove_self_via_leader_route_nor_founding_payer():
    admin_client = client_for(_admin())
    leader, invitees, _ev, client, order_ref, team_ref = build(2, reward=0, min_size=2, max_size=4)
    pay(client, order_ref)
    m0 = invitees[0]
    s_payer = slot_of_ref(team_ref, leader)
    s0 = slot_of_ref(team_ref, m0)

    assert (
        send(
            admin_client,
            "POST",
            f"/api/admin/teams/{team_ref}/leader",
            {"member_id": s0.ref, "reason": "Handoff."},
        ).status_code
        == 200
    )
    # Transferred leader cannot remove own ACCEPTED slot (409, never 500 deferred trigger).
    self_rem = send(client_for(m0), "DELETE", f"/api/teams/{team_ref}/members/{s0.ref}")
    assert self_rem.status_code == 409
    # Transferred leader cannot remove the founding payer (409).
    payer_rem = send(client_for(m0), "DELETE", f"/api/teams/{team_ref}/members/{s_payer.ref}")
    assert payer_rem.status_code == 409


@pytest.mark.srs("FR-REG-35", "FR-REG-36")
def test_cancel_team_replays_cleanly_after_prior_member_removal_and_skips_inactive_email():
    from apps.accounts.models import Account

    admin_client = client_for(_admin())
    leader, invitees, _ev, client, order_ref, team_ref = build(2, reward=20, min_size=2, max_size=4)
    pay(client, order_ref)
    s0 = slot_of_ref(team_ref, invitees[0])
    Account.objects.filter(pk=invitees[1].pk).update(state="SUSPENDED")

    assert (
        send(
            admin_client,
            "POST",
            f"/api/admin/teams/{team_ref}/members/{s0.ref}/remove",
            {"reason": "Remove one first."},
        ).status_code
        == 200
    )
    # Only leader + invitees[0] are ACTIVE -> suspended invitees[1] gets no email (#4).
    assert not EmailLog.objects.filter(template="team_changed_by_admin", account=invitees[1]).exists()

    first = send(admin_client, "POST", f"/api/admin/teams/{team_ref}/cancel", {"reason": "Whole team."})
    assert first.status_code == 200 and first.json()["replayed"] is False
    replay = send(admin_client, "POST", f"/api/admin/teams/{team_ref}/cancel", {"reason": "Whole team."})
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    conflict = send(admin_client, "POST", f"/api/admin/teams/{team_ref}/cancel", {"reason": "Other."})
    assert conflict.status_code == 409
    assert verify.problems() == [] and ledger_verify.problems() == []


@pytest.mark.srs("FR-TEAM-43", "FR-TEAM-44")
def test_prelock_admin_remove_invited_slot_refreshes_held_reason_so_reevaluation_confirms():
    from apps.registrations import reevaluation

    admin_client = client_for(_admin())
    leader, invitees, _ev, client, order_ref, team_ref = build(
        2, reward=20, min_size=2, max_size=4, accept=False
    )
    s0 = slot_of_ref(team_ref, invitees[0])
    s1 = slot_of_ref(team_ref, invitees[1])
    assert send(client_for(invitees[0]), "POST", f"/api/invitations/{s0.ref}/accept", {}).status_code == 200
    pay(client, order_ref)
    assert {r.held_reason for r in Registration.objects.filter(team__ref=team_ref)} == {
        "OUTSTANDING_INVITATIONS"
    }

    assert (
        send(
            admin_client,
            "POST",
            f"/api/admin/teams/{team_ref}/members/{s1.ref}/remove",
            {"reason": "Drop slow invitee."},
        ).status_code
        == 200
    )
    assert {r.held_reason for r in Registration.objects.filter(team__ref=team_ref)} == {"LOCK_SET_STALE"}
    assert reevaluation.run()["confirmed"] >= 1
    assert {r.state for r in Registration.objects.filter(team__ref=team_ref)} == {"CONFIRMED"}
    assert verify.problems() == []


@pytest.mark.srs("FR-REG-29")
def test_the_check_in_card_follows_removal_reinvitation_and_leader_transfer():
    admin_client = client_for(_admin())
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=0, min_size=2, max_size=4)
    pay(client, order_ref)
    m0, m1 = invitees
    old = Registration.objects.get(event=event, participant=m0)
    staying = Registration.objects.get(event=event, participant=m1)

    def roster(registration):
        registration.refresh_from_db()
        card = selectors.checkin_team_card(registration)
        return None if card is None else [member["unique_user_id"] for member in card["members"]]

    assert roster(old) == [leader.unique_user_id, m0.unique_user_id, m1.unique_user_id]

    # Removed: no roster for them, and they leave everyone else's.
    path = f"/api/admin/teams/{team_ref}/members/{slot_of_ref(team_ref, m0).ref}/remove"
    assert send(admin_client, "POST", path, {"reason": "Ineligible member."}).status_code == 200
    assert roster(old) is None
    assert roster(staying) == [leader.unique_user_id, m1.unique_user_id]

    # Transfer: the new leader is listed first.
    body = {"member_id": slot_of_ref(team_ref, m1).ref, "reason": "Original leader left."}
    assert send(admin_client, "POST", f"/api/admin/teams/{team_ref}/leader", body).status_code == 200
    assert roster(staying) == [m1.unique_user_id, leader.unique_user_id]

    # Invited again and accepted: a new registration holds the slot, so the cancelled one shows no roster.
    again = send(client_for(m1), "POST", f"/api/teams/{team_ref}/members", {"key": m0.sap_id})
    assert again.status_code in (200, 201), again.content
    slot = TeamMembership.objects.get(team__ref=team_ref, account=m0, state="INVITED")
    accepted = send(client_for(m0), "POST", f"/api/invitations/{slot.ref}/accept", {})
    assert accepted.status_code == 200, accepted.content
    new = Registration.objects.exclude(pk=old.pk).get(event=event, participant=m0)
    assert roster(new) == [m1.unique_user_id, leader.unique_user_id, m0.unique_user_id]
    assert old.state == "CANCELLED" and roster(old) is None
