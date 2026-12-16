# ruff: noqa: E501  (long lines in test data and SQL text)
"""The TEAM line of the checkout (4.6c1 TM-5, TM-6; FR-REG-5, 5a, FR-TEAM-20 to 22, 24, 32, 33, 39, FR-API-21;
AT-TEAM-01, 02, 06, 08, 15; AT-REG-15; review H-2, M-3, L-3)."""

from __future__ import annotations

import pytest

from apps.registrations.models import (
    CapacityReservation,
    OrderLineItem,
    Registration,
    Team,
    TeamMembership,
)
from tests.registrations.helpers import CHECKOUT, audit_rows, client_for, refused, send, tables_empty
from tests.registrations.team_world import (
    make_team,
    new_sap,
    person,
    slot_of,
    submit_team,
    team_body,
    team_event,
    validate_team,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def _blocking(response) -> dict:
    return refused(response, 409, "CHECKOUT_BLOCKED")["blocking"][0]


@pytest.mark.srs("FR-REG-4")
@pytest.mark.srs("FR-PAY-3d")
@pytest.mark.srs("FR-REG-5", "FR-TEAM-20", "FR-TEAM-21", "FR-TEAM-24", "FR-API-21", "FR-REG-9")
def test_a_team_checkout_makes_one_place_one_team_a_leader_slot_and_invited_slots():
    leader, active = person(), person()
    held_sap = new_sap()
    event = team_event(capacity=3)
    client = client_for(leader)
    response = submit_team(client, event, [active.sap_id, held_sap])
    assert response.status_code == 201, response.content
    line = response.json()["order"]["line_items"][0]
    assert line["mode"] == "TEAM" and line["team_id"].startswith("TM-")
    assert line["team"] == {"name": "Null Pointers", "size": 3, "invited": 1, "held": 1}
    team = Team.objects.get()
    assert team.leader_id == leader.pk and team.participant_type == "NMIMS"
    assert (
        CapacityReservation.objects.count(),
        Registration.objects.count(),
        OrderLineItem.objects.count(),
    ) == (1, 1, 1)
    event.refresh_from_db()
    assert (event.places_taken, event.places_reserved) == (0, 1)  # one place for the team (FR-REG-9)
    slots = {s.role: s for s in TeamMembership.objects.filter(team=team, role="LEADER")}
    assert slots["LEADER"].state == "ACCEPTED" and slots["LEADER"].account_id == leader.pk
    assert slot_of(team, active).state == "INVITED"
    held = slot_of(team, held=held_sap)
    assert held.account_id is None and held.state == "INVITED"
    assert (
        Registration.objects.get().team_id == team.pk
        and Registration.objects.get().participant_id == leader.pk
    )
    assert audit_rows("registration.team_created").count() == 1
    assert audit_rows("registration.team_member_invited").count() == 2


@pytest.mark.srs("FR-API-21", "FR-TEAM-22", "AT-TEAM-01")
def test_a_member_named_by_anything_but_a_key_is_refused_before_any_query():
    leader = person()
    event = team_event()
    client = client_for(leader)
    body = team_body(event, [new_sap()], total=10000)
    body["events"][0]["team"]["members"][0]["name"] = "Asha Rao"
    r = refused(send(client, "POST", CHECKOUT, body, key="tk-name-0001"))
    assert "events[0].team.members[0].name" in r["errors"]
    for bad in ({}, {"key": "abc"}, {"key": "1234567\x00"}, {"key": 12345678}):
        body["events"][0]["team"]["members"] = [bad]
        refused(send(client, "POST", CHECKOUT, body, key="tk-name-0002"))
    refused(
        send(client, "POST", CHECKOUT, {**team_body(event, [], total=10000), "team": {}}, key="tk-name-0003")
    )
    assert tables_empty()


@pytest.mark.srs("FR-API-21", "FR-REG-5")
def test_team_is_required_on_a_team_event_and_refused_on_a_solo_one():
    from tests.registrations.helpers import make_event

    leader = person()
    client = client_for(leader)
    team_ev, solo = team_event(), make_event()
    r = refused(
        send(
            client,
            "POST",
            CHECKOUT,
            {"events": [{"event": team_ev.slug}], "expected_total_amount": 10000},
            key="tk-req-0001",
        )
    )
    assert "events[0].team" in r["errors"]
    r = refused(send(client, "POST", CHECKOUT, team_body(solo, [], total=10000), key="tk-req-0002"))
    assert "events[0].team" in r["errors"]
    assert tables_empty()


def test_the_team_line_stays_refused_while_the_code_flag_is_off(monkeypatch):
    from apps.registrations import features

    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", False)
    leader = person()
    r = refused(submit_team(client_for(leader), team_event(), []))
    assert r["errors"]["events[0].team"] == "Team registration opens with a later release."
    assert tables_empty()


@pytest.mark.srs("FR-TEAM-39", "AT-TEAM-15")
def test_team_size_is_judged_at_checkout_with_held_slots_counted():
    leader = person()
    event = team_event(min_size=3, max_size=4)
    client = client_for(leader)
    for keys in ([new_sap()], [new_sap() for _ in range(4)]):
        item = _blocking(submit_team(client, event, keys))
        assert item["code"] == "TEAM_SIZE_INVALID" and item["field"] == "events[0].team.members"
    assert submit_team(client, event, [new_sap(), new_sap()]).status_code == 201


@pytest.mark.srs(
    "AT-REG-15",
    "FR-REG-5a",
    "FR-API-20a",
    "FR-TEAM-23",
    "FR-TEAM-32",
    "FR-TEAM-33",
    "AT-TEAM-06",
    "AT-TEAM-08",
)
def test_every_failing_member_is_listed_and_the_first_is_named_without_attribute_names():
    leader = person(year="3")
    fine = person(year="3")
    young = person(year="1")
    committed = person(year="3")
    event = team_event(eligible_years=["3"], max_size=8)
    make_team(committed, event, [new_sap()])  # committed to THIS event now, as another team's leader
    outsider = person(external=True)
    suspended = person(state="SUSPENDED", year="3")
    client = client_for(leader)
    keys = [fine.sap_id, young.sap_id, committed.sap_id, outsider.unique_user_id, suspended.sap_id]
    r = refused(submit_team(client, event, keys), 409, "CHECKOUT_BLOCKED")
    item = r["blocking"][0]
    assert item["code"] == "ELIGIBILITY_FAILED" and item["field"] == "events[0].team.members[1].key"
    assert "year" not in item["field"].split(".")[-1]
    got = {(m["index"], m["code"]) for m in item["members"]}
    assert got == {
        (1, "ELIGIBILITY_FAILED"),
        (2, "MEMBER_ALREADY_ON_TEAM"),
        (3, "TEAM_TYPE_MISMATCH"),
        (4, "MEMBER_NOT_ACTIVE"),
    }
    assert all(set(m) == {"index", "code", "field", "message"} for m in item["members"])
    assert Team.objects.filter(order__payer=leader).count() == 0


def test_an_unknown_unique_user_id_and_the_leaders_own_key_are_member_problems():
    leader = person()
    client = client_for(leader)
    event = team_event()
    item = _blocking(submit_team(client, event, ["TF26-ZZZZZZZZ"]))
    assert item["code"] == "MEMBER_NOT_FOUND"
    item = _blocking(submit_team(client, event, [leader.sap_id]))
    assert item["members"][0]["code"] == "VALIDATION_FAILED"
    other = person()
    item = _blocking(submit_team(client, event, [other.sap_id, other.unique_user_id]))
    assert [m["code"] for m in item["members"]] == ["MEMBER_ALREADY_ON_TEAM"]  # one person listed twice


@pytest.mark.srs("FR-TEAM-33", "AT-TEAM-06")
def test_a_sap_held_slot_on_an_external_team_is_a_type_mismatch_and_an_external_member_of_an_nmims_team_too():
    ext_leader = person(external=True)
    event = team_event(allow_nmims=True, allow_external=True)
    item = _blocking(submit_team(client_for(ext_leader), event, [new_sap()]))
    assert item["code"] == "TEAM_TYPE_MISMATCH"
    ext_member = person(external=True)
    item = _blocking(submit_team(client_for(person()), event, [ext_member.unique_user_id]))
    assert item["code"] == "TEAM_TYPE_MISMATCH"
    # AT-TEAM-07: an external team of external members, by Unique User ID
    assert submit_team(client_for(ext_leader), event, [ext_member.unique_user_id]).status_code == 201


@pytest.mark.srs("FR-TEAM-42", "AT-TEAM-16")
def test_a_team_checkout_at_the_roster_lock_is_blocked():
    from datetime import timedelta

    leader = person()
    event = team_event(lock_in=timedelta(seconds=-1))
    item = _blocking(submit_team(client_for(leader), event, [new_sap()]))
    assert item["code"] == "ROSTER_LOCKED"
    assert tables_empty()


@pytest.mark.srs("FR-API-19a", "FR-TEAM-23", "AT-REG-15")
def test_validate_is_the_on_entry_check_and_writes_nothing():
    leader = person(year="3")
    young = person(year="1")
    event = team_event(eligible_years=["3"])
    response = validate_team(client_for(leader), event, [young.sap_id])
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["checkout_allowed"] is False
    item = body["blocking"][0]
    assert (
        item["members"][0]["code"] == "ELIGIBILITY_FAILED"
        and item["members"][0]["field"] == "events[0].team.members[0].key"
    )
    assert tables_empty()


@pytest.mark.srs("FR-REG-5", "CK-11")
def test_the_same_key_and_team_replays_and_another_team_under_the_key_is_a_conflict():
    leader = person()
    member = person()
    event = team_event()
    client = client_for(leader)
    first = submit_team(client, event, [member.sap_id], key="tk-replay-01")
    assert first.status_code == 201
    again = submit_team(client, event, [member.sap_id], key="tk-replay-01")
    assert again.status_code == 201 and again.json()["replayed"] is True
    assert Team.objects.count() == 1
    other = submit_team(client, event, [person().sap_id], key="tk-replay-01")
    assert other.status_code == 409


@pytest.mark.srs("FR-TEAM-24")
def test_only_three_teams_may_hold_one_sap_id_for_one_event():
    event = team_event()
    sap = new_sap()
    for _ in range(3):
        assert submit_team(client_for(person()), event, [sap]).status_code == 201
    item = _blocking(submit_team(client_for(person()), event, [sap]))
    assert item["code"] == "MEMBER_NOT_FOUND" and "holding" in item["message"]


def test_the_request_hash_never_holds_a_bare_digest_of_a_member_key():
    import hashlib
    import json

    from apps.registrations.models import RegistrationOrder

    leader, sap = person(), new_sap()
    event = team_event()
    submit_team(client_for(leader), event, [sap])
    stored = RegistrationOrder.objects.get().request_hash
    plain = hashlib.sha256(
        json.dumps(
            {
                "events": [
                    {"event": event.pk, "option": None, "team": {"name": "Null Pointers", "members": sap}}
                ]
            }
        ).encode()
    ).hexdigest()
    assert stored != plain and sap not in stored
