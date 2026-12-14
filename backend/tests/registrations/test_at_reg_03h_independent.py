# ruff: noqa: S101  (test assertions)
"""AT-REG-03h: teams confirm and void at roster lock independently on the same PAID order alongside SOLO
and other TEAM items (slice 4.6d2; RL-11, FR-TEAM-43..44, FR-REG-6c, FR-REG-6e)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.events.models import RegisterableEvent
from apps.registrations import roster_lock, verify
from apps.registrations.models import Registration, RegistrationOrder, Team
from tests.registrations.helpers import CHECKOUT, client_for, make_event, send
from tests.registrations.team_world import person, team_event
from tests.registrations.test_team_confirmation import pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


@pytest.mark.srs("AT-REG-03h", "FR-TEAM-43", "FR-TEAM-44", "FR-REG-6c", "FR-REG-6e")
def test_at_reg_03h_voiding_incomplete_team_at_lock_leaves_solo_and_ready_team_confirmed():
    leader = person()
    ready_mate = person()
    slow_mate = person()
    solo_event = make_event(base_coin_reward=25, fee=5000)
    ready_team_ev = team_event(base_coin_reward=20, min_size=2, max_size=3, fee=5000)
    incomplete_team_ev = team_event(base_coin_reward=20, min_size=2, max_size=3, fee=5000)

    client = client_for(leader)
    res = send(
        client,
        "POST",
        CHECKOUT,
        {
            "events": [
                {"event": solo_event.slug},
                {
                    "event": ready_team_ev.slug,
                    "team": {"name": "Ready", "members": [{"key": ready_mate.sap_id}]},
                },
                {
                    "event": incomplete_team_ev.slug,
                    "team": {"name": "Slow", "members": [{"key": slow_mate.sap_id}]},
                },
            ],
            "expected_total_amount": 15000,
        },
        key="order-multi-lock-1",
    )
    assert res.status_code == 201, res.content
    order = res.json()["order"]
    order_ref = order["order_id"]
    ready_team_ref = next(li["team_id"] for li in order["line_items"] if li["event"] == ready_team_ev.slug)
    slow_team_ref = next(
        li["team_id"] for li in order["line_items"] if li["event"] == incomplete_team_ev.slug
    )

    assert (
        send(
            client_for(ready_mate),
            "POST",
            f"/api/invitations/{slot_of_ref(ready_team_ref, ready_mate).ref}/accept",
        ).status_code
        == 200
    )
    pay(client, order_ref)

    assert Registration.objects.get(order__ref=order_ref, event=solo_event).state == "CONFIRMED"
    assert {r.state for r in Registration.objects.filter(team__ref=ready_team_ref)} == {"CONFIRMED"}
    assert {r.state for r in Registration.objects.filter(team__ref=slow_team_ref)} == {
        "PENDING_TEAM_CONFIRMATION"
    }

    RegisterableEvent.objects.filter(pk__in=[ready_team_ev.pk, incomplete_team_ev.pk]).update(
        roster_lock_at=timezone.now() - timedelta(minutes=1)
    )
    result = roster_lock.run()
    assert result["locked"] == 2 and result["voided_teams"] == 1

    assert Registration.objects.get(order__ref=order_ref, event=solo_event).state == "CONFIRMED"
    assert {r.state for r in Registration.objects.filter(team__ref=ready_team_ref)} == {"CONFIRMED"}
    assert {r.state for r in Registration.objects.filter(team__ref=slow_team_ref)} == {"VOID"}
    assert RegistrationOrder.objects.get(ref=order_ref).state == "PAID"
    assert Team.objects.get(ref=ready_team_ref).locked_at is not None
    assert Team.objects.get(ref=slow_team_ref).locked_at is not None
    assert verify.problems() == []
