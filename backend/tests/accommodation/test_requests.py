"""Hostel accommodation requests: the participant's own request and the Admin's review."""

from __future__ import annotations

import json

import pytest

from apps.accommodation.models import HostelRequest, RequestStatus
from apps.accounts.models import Role
from apps.audit.models import AuditLog
from tests.access.helpers import signed_in
from tests.accommodation.world import open_requests
from tests.accounts.auth_api import Api, account

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _requests_mode():
    """PR #4's flow answers only while the Admin's intake mode is REQUESTS (ED-34; the default is CLOSED)."""
    open_requests()


URL = "/api/accommodation/request"
ADMIN_LIST = "/api/admin/accommodation/requests"


def body(**overrides) -> dict:
    data = {
        "gender": "FEMALE",
        "room_type": "NON_AC",
        "check_in": "2027-02-17",
        "check_out": "2027-02-20",
        "arrival": "EVENING",
        "travel_mode": "TRAIN",
        "travelling_from": "Mumbai",
        "emergency_name": "Asha Verma",
        "emergency_relation": "Mother",
        "emergency_phone": "9123456780",
        "food": "VEG",
        "medical": "",
        "accessibility": "",
        "roommates": "",
    }
    data.update(overrides)
    return data


def put(api: Api, data: dict):
    return api.client.put(URL, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=api.token)


def delete(api: Api):
    return api.client.delete(URL, HTTP_X_CSRFTOKEN=api.token)


def patch(api: Api, pk: int, data: dict):
    return api.client.patch(
        f"{ADMIN_LIST}/{pk}", json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=api.token
    )


def test_a_participant_requests_reads_edits_and_withdraws_a_room():
    person = account(sap="70011112222")
    api = signed_in(person)
    assert api.get(URL).json() == {"ok": True, "request": None}

    created = put(api, body())
    assert created.status_code == 201
    req = created.json()["request"]
    assert (req["status"], req["nights"], req["room_type"], req["food"]) == ("PENDING", 3, "NON_AC", "VEG")
    assert AuditLog.objects.filter(action="accommodation.requested", participant=person).count() == 1

    edited = put(api, body(room_type="AC", food="JAIN"))
    assert edited.status_code == 200
    assert (edited.json()["request"]["room_type"], edited.json()["request"]["food"]) == ("AC", "JAIN")
    assert HostelRequest.objects.filter(account=person).count() == 1

    assert delete(api).status_code == 200
    assert api.get(URL).json()["request"] is None
    assert AuditLog.objects.filter(action="accommodation.withdrawn", participant=person).count() == 1


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"food": "NON_VEG"}, "food"),  # only vegetarian and Jain meals are offered
        ({"room_type": "SUITE"}, "room_type"),
        ({"gender": ""}, "gender"),
        ({"check_out": "2027-02-17"}, "check_out"),  # not after check-in
        ({"check_out": "2027-03-01"}, "check_out"),  # more than seven nights
        ({"check_in": "17/02/2027"}, "check_in"),
        ({"emergency_phone": "12345"}, "emergency_phone"),
        ({"emergency_phone": "9876543210"}, "emergency_phone"),  # the participant's own number
        ({"travelling_from": "  "}, "travelling_from"),
    ],
)
def test_an_invalid_request_is_refused_field_by_field(overrides, field):
    person = account(sap="70011113333")
    person.mobile = "9876543210"
    person.save(update_fields=["mobile"])
    response = put(signed_in(person), body(**overrides))
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_FAILED"
    assert field in response.json()["errors"]
    assert not HostelRequest.objects.exists()


def test_staff_cannot_request_and_participants_cannot_review():
    admin = signed_in(account(role=Role.ADMIN))
    assert admin.get(URL).status_code == 403
    participant = signed_in(account(sap="70011114444"))
    assert participant.get(ADMIN_LIST).status_code == 403
    assert signed_in(account(role=Role.COIN_MANAGER)).get(ADMIN_LIST).status_code == 403


def test_an_admin_lists_filters_and_decides_and_the_participant_sees_the_note():
    person = account(sap="70011115555")
    mine = signed_in(person)
    put(mine, body(gender="MALE", room_type="AC"))
    other = account(sap="70011116666")
    put(signed_in(other), body())

    admin_account = account(role=Role.ADMIN)
    admin = signed_in(admin_account)
    listed = admin.get(ADMIN_LIST).json()
    assert listed["count"] == 2
    assert listed["results"][0]["participant"]["sap_id"] == "70011115555"
    # review M-2: there is no gender filter; an unknown parameter is ignored, never a way to read a gender
    assert admin.get(ADMIN_LIST, data={"gender": "MALE"}).json()["count"] == 2
    assert admin.get(ADMIN_LIST, data={"room_type": "NON_AC"}).json()["count"] == 1
    assert admin.get(ADMIN_LIST, data={"q": "70011116666"}).json()["count"] == 1
    assert admin.get(ADMIN_LIST, data={"status": "NOPE"}).status_code == 400

    pk = listed["results"][0]["id"]
    decided = patch(admin, pk, {"status": "APPROVED", "note": "Hostel B, room 12"})
    assert decided.status_code == 200
    assert decided.json()["request"]["decided_by"] == admin_account.full_name
    seen = mine.get(URL).json()["request"]
    assert (seen["status"], seen["decision_note"]) == (RequestStatus.APPROVED, "Hostel B, room 12")
    assert AuditLog.objects.filter(action="accommodation.decided", new_status="APPROVED").count() == 1

    summary = admin.get("/api/admin/accommodation/summary").json()
    assert summary["total"] == 2
    assert summary["by_status"]["APPROVED"] == 1 and summary["by_status"]["PENDING"] == 1
    assert summary["by_gender"] == {"MALE": 1, "FEMALE": 1}

    # an edit after a decision goes back to review and clears the old note
    again = put(mine, body(gender="MALE", room_type="NON_AC")).json()["request"]
    assert (again["status"], again["decision_note"]) == ("PENDING", "")


def test_a_decision_needs_a_known_status_and_an_existing_request():
    admin = signed_in(account(role=Role.ADMIN))
    assert patch(admin, 999999, {"status": "APPROVED", "note": "Checked."}).status_code == 404
    put(signed_in(account(sap="70011117777")), body())
    pk = HostelRequest.objects.get().pk
    refused = patch(admin, pk, {"status": "MAYBE"})
    assert refused.status_code == 400 and "status" in refused.json()["errors"]
