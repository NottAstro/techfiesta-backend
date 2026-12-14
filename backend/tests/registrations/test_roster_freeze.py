# ruff: noqa: S101  (test assertions)
"""Post-lock roster freeze for participants: once `roster_lock_at` passes, invite, accept, and member
self-removal are refused (slice 4.6d2; RL-11, FR-TEAM-42)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.events.models import RegisterableEvent
from tests.registrations.helpers import client_for, send
from tests.registrations.team_world import new_sap, person
from tests.registrations.test_team_confirmation import build, pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


@pytest.mark.srs("FR-TEAM-42", "FR-TEAM-43")
def test_participant_roster_mutations_refused_after_roster_lock_at():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=20, min_size=2, max_size=4)
    pay(client, order_ref)
    extra = person()

    # Pre-lock: invite extra succeeds (slot INVITED).
    add = send(client, "POST", f"/api/teams/{team_ref}/members", {"key": extra.sap_id})
    assert add.status_code == 201
    extra_slot = slot_of_ref(team_ref, extra)
    victim_slot = slot_of_ref(team_ref, invitees[0])

    RegisterableEvent.objects.filter(pk=event.pk).update(
        roster_lock_at=timezone.now() - timedelta(seconds=10)
    )

    r_inv = send(client, "POST", f"/api/teams/{team_ref}/members", {"key": new_sap()})
    assert r_inv.status_code == 409

    r_acc = send(client_for(extra), "POST", f"/api/invitations/{extra_slot.ref}/accept", {})
    assert r_acc.status_code == 409

    r_rem = send(client, "DELETE", f"/api/teams/{team_ref}/members/{victim_slot.ref}")
    assert r_rem.status_code == 409
