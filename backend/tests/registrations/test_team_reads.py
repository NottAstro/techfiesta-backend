# ruff: noqa: E501  (long lines in test data and SQL text)
"""The team and invitation reads (4.6c1 TM-21; FR-TEAM-25, 30, 52; ED-07; review L-4)."""

from __future__ import annotations

import pytest

from tests.registrations.helpers import client_for, refused, send
from tests.registrations.team_world import make_team, new_sap, person, slot_of, team_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]
MEMBER_KEYS = {"member_id", "role", "name", "account_state", "invitation_state"}


def _world():
    leader, invitee = person(full_name="Ravi K"), person(full_name="Asha Rao")
    sap = new_sap()
    team, lead = make_team(leader, team_event(), [invitee.sap_id, sap])
    return leader, invitee, sap, team, lead


@pytest.mark.srs("FR-TEAM-30", "FR-TEAM-25", "ED-07", "FR-TEAM-52")
def test_the_leader_sees_names_and_states_only_a_held_slot_has_no_name_and_no_key():
    leader, invitee, sap, team, lead = _world()
    r = send(lead, "GET", f"/api/teams/{team.ref}")
    assert r.status_code == 200 and r["Cache-Control"] == "private, no-store"
    body = r.json()["team"]
    assert body["state"] == "AWAITING_PAYMENT" and body["fee"] == {"type": "PAID", "paid": False}
    assert body["size"] == {"current": 3, "min": 2, "max": 4, "slots_open": 1}
    assert body["order_id"].startswith("OR-")
    assert {m["invitation_state"] for m in body["members"]} == {"ACCEPTED", "INVITED"}
    assert all(set(m) == MEMBER_KEYS for m in body["members"])
    held = next(m for m in body["members"] if m["account_state"] == "NOT_ACTIVATED")
    assert held["name"] is None
    assert (
        sap not in r.content.decode()
        and invitee.sap_id not in r.content.decode()
        and invitee.email not in r.content.decode()
    )
    assert {b["code"] for b in body["blocking"]} == {"OUTSTANDING_INVITATIONS", "TEAM_SIZE"}
    # a rename shows at once (FR-TEAM-52)
    invitee.full_name = "Asha R"
    invitee.save()
    names = [m["name"] for m in send(lead, "GET", f"/api/teams/{team.ref}").json()["team"]["members"]]
    assert "Asha R" in names


@pytest.mark.srs("FR-TEAM-30")
def test_an_invitee_sees_the_team_without_the_order_and_a_stranger_gets_404():
    leader, invitee, sap, team, lead = _world()
    r = send(client_for(invitee), "GET", f"/api/teams/{team.ref}")
    assert r.status_code == 200
    body = r.json()["team"]
    assert "order_id" not in body and "blocking" not in body
    refused(send(client_for(person()), "GET", f"/api/teams/{team.ref}"), 404, "NOT_FOUND")
    refused(send(client_for(invitee), "GET", "/api/teams/TM-00000000"), 404, "NOT_FOUND")


@pytest.mark.srs("FR-TEAM-26", "FR-TEAM-30", "AT-TEAM-03")
def test_the_invitee_lists_their_invitations_at_once_with_the_fee_status_and_a_roster():
    leader, invitee, sap, team, lead = _world()
    client = client_for(invitee)
    r = send(client, "GET", "/api/invitations")
    assert r.status_code == 200
    rows = r.json()["results"] if "results" in r.json() else r.json()["data"]
    assert len(rows) == 1
    item = rows[0]
    assert item["state"] == "INVITED" and item["can_respond"] is True and item["blocked_reason"] is None
    assert item["team"]["leader_name"] == "Ravi K" and item["team"]["fee"] == {"type": "PAID", "paid": False}
    assert len(item["team"]["members"]) == 3
    send(client, "POST", f"/api/invitations/{slot_of(team, invitee).ref}/decline", {})
    rows = send(client, "GET", "/api/invitations?state=DECLINED").json()
    rows = rows["results"] if "results" in rows else rows["data"]
    assert rows[0]["state"] == "DECLINED" and "members" not in rows[0]["team"]
    refused(send(client, "GET", "/api/invitations?state=NOPE"))
    assert send(client_for(person()), "GET", "/api/invitations").json()["count"] == 0


def test_registration_and_order_reads_gain_additive_team_fields():
    leader, invitee, sap, team, lead = _world()
    orders = send(lead, "GET", "/api/orders").json()
    items = (orders["results"] if "results" in orders else orders["data"])[0]["line_items"]
    assert items[0]["team_id"] == team.ref and items[0]["team"]["size"] == 3
    regs = send(lead, "GET", "/api/registrations").json()
    reg = (regs["results"] if "results" in regs else regs["data"])[0]
    assert reg["team"] == {"team_id": team.ref, "name": "Null Pointers", "role": "LEADER"}
    assert reg["pending_reason"] is None and reg["order_id"].startswith("OR-")
