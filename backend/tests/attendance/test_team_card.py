# ruff: noqa: S101
"""The team half of the FR-REG-29 card (4.6e plan CI-8): the team name and its members' names and Unique User
IDs, and nothing else about a teammate."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role
from apps.events.models import RegisterableEvent
from apps.registrations import features
from apps.registrations.models import Registration, TeamMembership
from tests.attendance.helpers import Desk, staff_member
from tests.registrations.helpers import send
from tests.registrations.team_world import client_for, make_team, new_sap, person, team_event

pytestmark = pytest.mark.django_db


@pytest.mark.srs("FR-REG-29")
def test_the_card_names_the_team_and_its_members_and_nothing_else_about_them(monkeypatch):
    # The TEAM checkout line stays off in code (4.6c1 M-3); only this test switches it on to build a team.
    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)
    event = team_event(max_size=4)
    leader, mate, invited = person(), person(), person()
    held = new_sap()  # a SAP ID with no account yet: never shown
    team, _ = make_team(leader, event, [mate.sap_id, invited.sap_id, held])
    slot = TeamMembership.objects.get(team=team, account=mate)
    accepted = send(client_for(mate), "POST", f"/api/invitations/{slot.ref}/accept", {})
    assert accepted.status_code == 200, accepted.content
    Account.objects.filter(pk=mate.pk).update(mobile="+919800000002", state=AccountState.SUSPENDED)
    RegisterableEvent.objects.filter(pk=event.pk).update(
        state="LIVE", roster_lock_at=timezone.now() - timedelta(minutes=1)
    )
    event.refresh_from_db()
    desk = Desk(staff_member(Role.EVENT_COORDINATOR, event), event)

    registration = Registration.objects.get(event=event, participant=leader)
    body = desk.key_in(registration).json()  # unpaid rows hold no QR yet; keyed in by reference

    card = body["card"]
    assert card["team"] == {
        "name": team.name,
        "members": [
            {"name": leader.full_name, "unique_user_id": leader.unique_user_id},
            {"name": mate.full_name, "unique_user_id": mate.unique_user_id},
        ],
    }
    assert card["account_flag"] is None  # a teammate's flag is never shown (ED-C16 item 8)
    text = str(body)
    for secret in (mate.email, mate.sap_id, "+919800000002", held, "SUSPENDED", invited.unique_user_id):
        assert secret not in text, secret

    # The member's own scan, and the key lookup, show the same team.
    member_registration = Registration.objects.get(event=event, participant=mate)
    assert desk.key_in(member_registration).json()["card"]["team"] == card["team"]
    assert desk.lookup(mate.unique_user_id).json()["card"]["team"] == card["team"]
