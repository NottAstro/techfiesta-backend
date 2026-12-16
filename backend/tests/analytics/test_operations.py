# ruff: noqa: E501
"""4.14a2: the teams, attendance and SideQuest groups (FR-ANL-2), the team funnel (FR-ANL-7, AT-ANL-02),
real stage transitions (AT-ANL-01) and the rounding-surplus line (FR-REG-16, AT-ANL-03)."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Account, AccountState
from apps.registrations import staff as team_staff
from tests.analytics.world import admin_api, by_key, fetch, group, value
from tests.attendance.helpers import Desk, live_event, staff_member
from tests.registrations.helpers import client_for, make_participant, set_confirmed
from tests.registrations.team_world import make_team, mark_paid, person, team_event
from tests.registrations.test_team_confirmation import build, pay

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("team_on"),
]


@pytest.fixture
def team_on(monkeypatch):
    """The TEAM checkout line is off in code (TEAM_CHECKOUT_ENABLED stays False); tests switch it on."""
    from apps.registrations import features

    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)


from tests.payments.conftest import _fake_gateway, advance  # noqa: E402, F401


def block(api, event) -> dict:
    return fetch(api, "funnel", event=event.ref)["events"][0]


@pytest.mark.srs("FR-ANL-7", "AT-ANL-02")
def test_the_team_funnel_shows_paid_and_unconfirmed_teams_with_their_reasons():
    event = team_event(min_size=3)
    leader, invitee = person(), person()
    waiting, _ = make_team(
        leader, event, [invitee.sap_id, person().sap_id]
    )  # invitations out, and below minimum
    mark_paid(waiting)
    make_team(
        person(), event, [person().sap_id, person().sap_id], name="Unpaid"
    )  # not paid: not in the block
    suspended = person()
    small = team_event()
    held, _ = make_team(suspended, small, [person().sap_id], name="Held")
    mark_paid(held)
    Account.objects.filter(pk=suspended.pk).update(state=AccountState.SUSPENDED)
    api = admin_api()

    teams = block(api, event)["teams"]
    assert (teams["paid"], teams["confirmed"], teams["waiting"], teams["voided"]) == (1, 0, 1, 0)
    assert teams["reasons"] == {
        "invitations_outstanding": 1,
        "accounts_not_activated": 0,
        "below_minimum": 1,
        "other": 0,
    }
    assert teams["unconfirmed"] == [
        {"team": waiting.ref, "status": "WAITING", "reasons": ["invitations_outstanding", "below_minimum"]}
    ]
    other = block(api, small)["teams"]
    assert other["reasons"]["accounts_not_activated"] == 1
    text = json.dumps(fetch(api, "funnel"))
    for name in ("Null Pointers", "Held", leader.full_name, invitee.sap_id, suspended.unique_user_id):
        assert name not in text  # refs only


@pytest.mark.srs("FR-ANL-5", "FR-ANL-6", "AT-ANL-01", "FR-ANL-12", "FR-ANL-13", "AT-ANL-03", "FR-REG-16")
def test_real_confirmation_and_check_in_move_the_funnel_and_the_team_split_leaves_no_surplus():
    _leader, _invitees, event, client, order_ref, _team_ref = build(2, reward=50)  # three members
    pay(client, order_ref)
    api = admin_api()
    row = block(api, event)
    assert [s["count"] for s in row["stages"]] == [3, 3, 3, 0]
    assert all(s["available"] for s in row["stages"])
    assert (row["teams"]["paid"], row["teams"]["confirmed"], row["teams"]["unconfirmed"]) == (1, 1, [])
    report = fetch(api, "circulation")
    assert report["rounding_surplus"] == {"available": True, "coins": 0, "teams": 0}  # 17 + 17 + 16 = 50
    assert report["balanced"] is True
    # a team holding more than its event's reward is shown, never assumed away
    type(event).objects.filter(pk=event.pk).update(base_coin_reward=45)
    assert fetch(api, "circulation")["rounding_surplus"] == {"available": True, "coins": 5, "teams": 1}


@pytest.mark.srs("FR-ANL-2")
def test_the_teams_group_counts_and_agrees_with_the_at_risk_report():
    risky_event = team_event(min_size=2)
    make_team(person(), risky_event, [person().sap_id])  # pending payment, invitation out
    lonely = team_event(min_size=3)
    make_team(person(), lonely, [person().sap_id, person().sap_id], name="Two")
    _leader, _invitees, done, client, order_ref, _ref = build(1, reward=10)
    pay(client, order_ref)
    body = group(admin_api(), "teams")
    assert value(body, "teams.formed") == 3 and value(body, "teams.confirmed") == 1
    assert value(body, "teams.invitations_outstanding") == 3
    expected = 0
    for event in (risky_event, lonely, done):
        event.refresh_from_db()
        for item in team_staff.at_risk_of_event(event, now=timezone.now()):
            codes = {r["code"] for r in item["reasons"]}
            expected += bool(codes & {"OUTSTANDING_INVITATIONS", "ACCOUNT_NOT_ACTIVE", "TEAM_SIZE"})
    assert expected == 2 and value(body, "teams.at_risk") == expected
    # past the roster lock nothing is "at risk before lock"
    for event in (risky_event, lonely):
        type(event).objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))
    assert value(group(admin_api(), "teams"), "teams.at_risk") == 0


@pytest.mark.srs("FR-ANL-2", "FR-ANL-4")
def test_the_attendance_group_counts_by_event_and_method():
    event = live_event("Robo Race")
    desk = Desk(staff_member("VOLUNTEER", event), event)
    rows = [set_confirmed(make_participant(), event) for _ in range(4)]
    assert desk.scan(rows[0]).status_code in (200, 201)
    assert desk.key_in(rows[1]).status_code in (200, 201)
    body = group(admin_api(), "attendance")
    assert (
        value(body, "attendance.confirmed"),
        value(body, "attendance.checked_in"),
        value(body, "attendance.rate"),
    ) == (4, 2, 50.0)
    assert [value(body, f"attendance.method.{m}") for m in ("QR", "KEY", "MANUAL")] == [1, 1, 0]
    assert value(body, f"attendance.event.{event.ref}") == 2
    assert value(body, f"attendance.event.{event.ref}.rate") == 50.0
    assert block(admin_api(), event)["stages"][3]["count"] == 2
    assert client_for(make_participant()).get("/api/admin/analytics/dashboard/attendance").status_code == 403


def test_empty_groups_answer_zero_counts_and_null_rates_and_challenges_is_not_a_route():
    api = admin_api()
    body = group(api, "attendance")
    assert value(body, "attendance.rate") is None
    body = group(api, "sidequest")
    assert value(body, "sidequest.attempts") == 0 and value(body, "sidequest.flag_rate") is None
    assert api.get("/api/admin/analytics/dashboard/challenges").status_code == 404


@pytest.mark.srs("NFR-ANL-1")
def test_the_new_groups_and_the_team_funnel_run_a_fixed_number_of_statements():
    api = admin_api()
    paths = ("dashboard/teams", "dashboard/attendance", "dashboard/sidequest", "funnel", "oversight")

    def counts():
        out = {}
        for path in paths:
            with CaptureQueriesContext(connection) as ctx:
                assert api.client.get(f"/api/admin/analytics/{path}").status_code == 200
            out[path] = len(ctx.captured_queries)
        return out

    def seed(n):
        for i in range(n):
            event = team_event()
            team, _ = make_team(person(), event, [person().sap_id], name=f"T{i}")
            mark_paid(team)
            set_confirmed(make_participant(), live_event())

    seed(1)
    one = counts()
    seed(4)
    assert counts() == one
    assert by_key(group(api, "teams"))["teams.ever_created"]["value"] == 5
    assert max(one.values()) <= 20, one
