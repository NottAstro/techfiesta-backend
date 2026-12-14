# ruff: noqa: S101  (test assertions)
"""AT-TEAM-18: teams below minimum size void at lock and kept coins reverse as SYSTEM; complete confirmed
teams stay confirmed while open invitations expire (slice 4.6d2; RL-11, B-7, ED-C19 (c))."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.events.models import RegisterableEvent
from apps.ledger import verify as ledger_verify
from apps.ledger.models import Balance, LedgerEntry, ReversalRequest
from apps.registrations import roster_lock, verify
from apps.registrations.models import Registration, Team, TeamMembership
from tests.registrations.helpers import send
from tests.registrations.test_team_confirmation import build, pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


@pytest.mark.srs("AT-TEAM-18", "FR-TEAM-42", "FR-TEAM-43", "FR-TEAM-44", "FR-REG-6c", "FR-REG-12")
def test_at_team_18_below_min_after_removal_voids_at_lock_and_reverses_kept_rewards():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=3)
    pay(client, order_ref)
    victim = invitees[0]
    victim_slot = slot_of_ref(team_ref, victim)
    assert send(client, "DELETE", f"/api/teams/{team_ref}/members/{victim_slot.ref}").status_code == 200

    # Remaining two members are held with TEAM_SIZE and keep their 10 Base Coins each (ED-37).
    others = list(Registration.objects.filter(team__ref=team_ref).exclude(participant=victim).order_by("id"))
    assert {r.state for r in others} == {"PENDING_TEAM_CONFIRMATION"}
    assert {r.held_reason for r in others} == {"TEAM_SIZE"}
    assert {r.base_coins_awarded for r in others} == {10}
    assert all(r.qr_token for r in others)

    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))
    result = roster_lock.run()
    assert result["voided_teams"] == 1 and result["voided_rows"] == 2

    event.refresh_from_db()
    assert event.places_taken == 0
    for row in others:
        row.refresh_from_db()
        assert (row.state, row.void_reason, row.held_reason, row.held_at) == (
            "VOID",
            "ROSTER_LOCK",
            None,
            None,
        )
        assert row.qr_invalidated_at is not None

    # Leader removed victim (1 SYSTEM reversal) + lock voided 2 kept rows (2 SYSTEM reversals) = 3 total.
    sys_reqs = ReversalRequest.objects.filter(
        requested_by__isnull=True, requested_role="SYSTEM", state="APPLIED"
    )
    assert sys_reqs.count() == 3
    assert LedgerEntry.objects.filter(type="REVERSAL").count() == 3
    assert Balance.objects.get(participant=leader).balance == 0
    assert Balance.objects.get(participant=invitees[1]).balance == 0
    assert verify.problems() == [] and ledger_verify.problems() == []


@pytest.mark.srs("FR-TEAM-42", "FR-TEAM-43", "FR-TEAM-44")
def test_confirmed_team_meeting_min_size_keeps_registrations_while_expiring_spare_invites():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=2, max_size=4)
    from tests.registrations.helpers import send as _send
    from tests.registrations.team_world import new_sap

    pay(client, order_ref)
    assert {r.state for r in Registration.objects.filter(team__ref=team_ref)} == {"CONFIRMED"}
    spare_sap = new_sap()
    add = _send(client, "POST", f"/api/teams/{team_ref}/members", {"key": spare_sap})
    assert add.status_code == 201, add.content

    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))
    result = roster_lock.run()
    assert result["locked"] == 1 and result["voided_teams"] == 0
    assert result["expired_slots"] == 1 and result["purged_keys"] == 1
    assert Team.objects.get(ref=team_ref).locked_at is not None
    assert {r.state for r in Registration.objects.filter(team__ref=team_ref)} == {"CONFIRMED"}
    assert TeamMembership.objects.get(team__ref=team_ref, state="EXPIRED").expire_reason == "ROSTER_LOCK"
    assert verify.problems() == []
