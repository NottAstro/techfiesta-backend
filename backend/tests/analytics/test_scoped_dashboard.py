"""C-1 (FR-ANL-1; SRS §2.4 "View analytics dashboard": `S` for Coin Manager, SideQuest Manager, Event
Coordinator and Vendor; ED-35, ED-C16): each sees only its own module, assigned events or stall, as aggregates
with no personal data. `VIEW_ANALYTICS` stays Admin only."""

from __future__ import annotations

import json

import pytest

from apps.accounts.models import Role
from apps.attendance.models import AttendanceRecord
from apps.events.models import EventStaffAssignment
from apps.ledger.types import EntryType
from tests.accounts.auth_api import Api
from tests.analytics.world import BASE, api_for, confirmed_redemption
from tests.attendance.helpers import Desk, live_event, staff_member
from tests.festival.fest_helpers import client_for, make_account
from tests.ledger.helpers import credit
from tests.redemption.world import make_scene
from tests.registrations.helpers import make_participant, set_confirmed

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

URL = "/api/admin/staff-dashboard"
SCOPED = [Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VENDOR]
BARRED = [role for role in Role.values if role not in SCOPED]
FORBIDDEN_WORDS = ("email", "mobile", "sap_id", "medical", "accessibility", "gender", "emergency", "welfare")


def read(account, status: int = 200) -> dict:
    response = client_for(account).get(URL)
    assert response.status_code == status, response.content
    return response.json()


def values(body: dict) -> dict:
    return {f["key"]: f["value"] for f in body["figures"]}


def assert_no_personal_data(body: dict, *people) -> None:
    text = json.dumps(body).lower()
    for word in FORBIDDEN_WORDS:
        assert word not in text, word
    for person in people:
        for value in (person.email, person.full_name, person.unique_user_id):
            assert value.lower() not in text, value


@pytest.mark.srs("FR-ANL-1")
def test_an_anonymous_caller_is_refused_401():
    assert Api().get(URL).status_code == 401


@pytest.mark.srs("FR-ANL-1")
@pytest.mark.parametrize("role", BARRED)
def test_every_other_role_is_refused_403(role):
    response = api_for(role).get(URL)
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


@pytest.mark.srs("FR-ANL-1")
@pytest.mark.parametrize("role", SCOPED)
def test_a_scoped_role_is_still_refused_every_admin_analytics_route(role):
    api = api_for(role)
    for path in ("dashboard/coins", "circulation", "funnel", "holds", "indicators"):
        assert api.get(f"{BASE}/{path}").status_code == 403, path


@pytest.mark.srs("FR-ANL-1")
def test_the_route_is_get_only_and_never_cached():
    client = client_for(make_account(Role.COIN_MANAGER))
    assert client.get(URL)["Cache-Control"] == "no-store"
    token = client.cookies["csrftoken"].value
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        response = client.generic(method, URL, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=token)
        assert response.status_code == 405, method


@pytest.mark.srs("FR-ANL-1")
def test_a_coin_manager_sees_coin_aggregates_only():
    participant = make_participant(full_name="Private Person")
    credit(participant, 300, EntryType.TOPUP_CREDIT)
    body = read(make_account(Role.COIN_MANAGER))
    assert body["role"] == "COIN_MANAGER" and body["computed_at"] and body["events"] == []
    figures = values(body)
    assert figures["coins.issued"] == 300 and figures["coins.in_circulation"] == 300
    assert figures["coin_requests.adjustments_pending"] == 0
    assert figures["coin_requests.reversals_pending"] == 0
    assert not [k for k in figures if k.split(".")[0] not in ("coins", "coin_requests", "inventory")]
    assert_no_personal_data(body, participant)


@pytest.mark.srs("FR-ANL-1")
def test_a_sidequest_manager_sees_sidequest_aggregates_only():
    body = read(make_account(Role.SIDEQUEST_MANAGER))
    figures = values(body)
    assert figures["sidequest.attempts"] == 0
    assert not [k for k in figures if not k.startswith("sidequest.")]
    assert body["events"] == []
    assert_no_personal_data(body)


@pytest.mark.srs("FR-ANL-1")
def test_a_coordinator_sees_only_assigned_events():
    mine, theirs = live_event("Mine"), live_event("Theirs")
    me = staff_member(Role.EVENT_COORDINATOR, mine)
    staff_member(Role.EVENT_COORDINATOR, theirs)
    people = [make_participant(full_name=f"Secret {n}") for n in range(3)]
    first = set_confirmed(people[0], mine)
    set_confirmed(people[1], mine)
    set_confirmed(people[2], theirs)
    Desk(me, mine).scan(first)
    assert AttendanceRecord.objects.count() == 1

    body = read(me)
    assert body["events"] == [
        {
            "ref": mine.ref,
            "title": "Mine",
            "state": "LIVE",
            "registered": 2,
            "confirmed": 2,
            "checked_in": 1,
        }
    ]
    figures = values(body)
    assert figures == {
        "events.assigned": 1,
        "events.registered": 2,
        "events.confirmed": 2,
        "events.checked_in": 1,
    }
    assert theirs.ref not in json.dumps(body)
    assert_no_personal_data(body, *people)


@pytest.mark.srs("FR-ANL-1")
def test_a_coordinator_who_is_unassigned_sees_nothing_of_the_event():
    event = live_event()
    me = staff_member(Role.EVENT_COORDINATOR, event)
    EventStaffAssignment.objects.filter(account=me).update(
        removed_at="2027-01-01T00:00:00+05:30", removed_by=make_account(Role.ADMIN)
    )
    body = read(me)
    assert body["events"] == [] and values(body)["events.assigned"] == 0


@pytest.mark.srs("FR-ANL-1")
def test_a_vendor_sees_only_its_own_stall():
    mine, theirs = make_scene(), make_scene()
    confirmed_redemption(mine)
    confirmed_redemption(theirs)
    confirmed_redemption(theirs)
    body = read(mine.vendor.account)
    figures = values(body)
    assert figures["stall.redemptions"] == 1 and figures["stall.coins"] == 70
    assert figures["stall.items_dispensed"] == 1
    assert figures[f"stall.stock.{mine.item.ref}"] == 9
    assert theirs.item.ref not in json.dumps(body) and theirs.vendor.ref not in json.dumps(body)
    assert_no_personal_data(body, mine.participant, theirs.participant)


@pytest.mark.srs("FR-ANL-1")
def test_a_vendor_account_with_no_stall_sees_nothing():
    make_scene()
    body = read(make_account(Role.VENDOR))
    assert body["figures"] == [] and body["events"] == []


@pytest.mark.srs("FR-ANL-1")
def test_the_requests_are_limited_per_account(monkeypatch):
    from apps.analytics import limits

    monkeypatch.setattr(limits, "LIMIT", 2)
    client = client_for(make_account(Role.COIN_MANAGER))
    assert [client.get(URL).status_code for _ in range(3)] == [200, 200, 429]
