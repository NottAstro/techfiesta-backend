# ruff: noqa: S101  (test assertions)
"""AT-TEAM-17: incomplete teams with unaccepted invitations are voided at roster lock (slice 4.6d2; RL-11,
FR-TEAM-42..44, FR-REG-12, FR-REG-23, ED-07). Zero refunds."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Account
from apps.audit.models import AuditLog
from apps.events.models import RegisterableEvent
from apps.notifications.models import EmailLog
from apps.payments.models import Payment
from apps.registrations import roster_lock, verify
from apps.registrations.models import CapacityReservation, Registration, Team, TeamMembership
from tests.registrations.helpers import client_for, send
from tests.registrations.team_world import new_sap, person, submit_team, team_event
from tests.registrations.test_team_confirmation import build, pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


@pytest.mark.srs("AT-TEAM-17", "FR-TEAM-42", "FR-TEAM-43", "FR-TEAM-44", "FR-REG-12", "FR-REG-23")
def test_at_team_17_outstanding_invitation_team_voids_at_roster_lock_and_returns_place():
    leader = person()
    joined = person()
    unregistered_sap = new_sap()
    event = team_event(base_coin_reward=40, min_size=3, max_size=4)
    client = client_for(leader)
    res = submit_team(client, event, [joined.sap_id, unregistered_sap])
    assert res.status_code == 201
    order_ref = res.json()["order"]["order_id"]
    team_ref = res.json()["order"]["line_items"][0]["team_id"]
    inv = slot_of_ref(team_ref, joined)
    assert send(client_for(joined), "POST", f"/api/invitations/{inv.ref}/accept").status_code == 200
    pay(client, order_ref)

    event.refresh_from_db()
    assert event.places_taken == 1
    assert {r.state for r in Registration.objects.filter(team__ref=team_ref)} == {"PENDING_TEAM_CONFIRMATION"}
    assert TeamMembership.objects.filter(
        team__ref=team_ref, state="INVITED", held_sap_id=unregistered_sap
    ).exists()
    before_payments = Payment.objects.count()

    # Pass the roster lock deadline and run the job.
    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))
    result = roster_lock.run()
    assert result["locked"] == 1
    assert result["voided_teams"] == 1
    assert result["voided_rows"] == 2
    assert result["expired_slots"] == 3
    assert result["purged_keys"] == 1
    assert result["blocked"] == 0

    event.refresh_from_db()
    assert event.places_taken == 0
    assert Team.objects.get(ref=team_ref).locked_at is not None
    assert set(
        Registration.objects.filter(team__ref=team_ref).values_list("state", "void_reason", "held_reason")
    ) == {("VOID", "ROSTER_LOCK", None)}
    assert set(TeamMembership.objects.filter(team__ref=team_ref).values_list("state", "expire_reason")) == {
        ("EXPIRED", "ROSTER_LOCK")
    }
    assert not TeamMembership.objects.filter(team__ref=team_ref, held_sap_id__isnull=False).exists()
    assert CapacityReservation.objects.filter(order__ref=order_ref).get().state == "CONVERTED"
    assert Payment.objects.count() == before_payments
    assert AuditLog.objects.filter(action="registration.voided", target_type="registration").count() == 2
    assert AuditLog.objects.filter(action="registration.team_locked", target_id=team_ref).count() == 1
    assert set(
        EmailLog.objects.filter(template="registration_voided").values_list("account_id", flat=True)
    ) == {leader.pk, joined.pk}
    assert verify.problems() == []


@pytest.mark.srs("FR-TEAM-42", "FR-TEAM-43", "FR-TEAM-44")
def test_roster_lock_is_idempotent_on_rerun_after_lock():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=0, min_size=3, accept=False)
    pay(client, order_ref)
    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))
    first = roster_lock.run()
    second = roster_lock.run()
    assert first["voided_teams"] == 1 and second["locked"] == 0 and second["voided_teams"] == 0
    assert Account.objects.filter(pk=leader.pk).exists()
    assert verify.problems() == []
