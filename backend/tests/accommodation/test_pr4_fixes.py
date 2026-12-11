"""The intake-mode switch over PR #4's hostel request flow (ED-34) and the three robustness fixes owed to it
(fixes to Jay Naik's PR #4 code): NUL-safe inputs (TD-42), festival-period bounds, a required decision
reason."""

from __future__ import annotations

import pytest

from apps.accommodation.models import HostelRequest
from apps.audit.actions import REASON_REQUIRED, AuditAction
from apps.festival.models import PlatformSettings
from tests.access.helpers import signed_in
from tests.accommodation.test_requests import ADMIN_LIST, URL, body, patch, put
from tests.accommodation.world import open_booking, open_requests, staff
from tests.accounts.auth_api import account

pytestmark = pytest.mark.django_db


@pytest.fixture
def requests_mode():
    open_requests()


def _request(admin_api):
    person = account(sap="70011112222")
    api = signed_in(person)
    assert put(api, body()).status_code == 201
    return api, HostelRequest.objects.get(account=person)


@pytest.mark.srs("FR-ACM-1", scope="infrastructure")
@pytest.mark.parametrize("mode", ["CLOSED", "BOOKING"])
def test_the_request_flow_answers_only_in_requests_mode(mode):
    person = account(sap="70011113333")
    api = signed_in(person)
    if mode == "BOOKING":
        open_booking()
    for call in (
        lambda: api.get(URL),
        lambda: put(api, body()),
        lambda: api.client.delete(URL, HTTP_X_CSRFTOKEN=api.token),
    ):
        response = call()
        assert response.status_code == 409, response.content
        errors = response.json()["errors"]
        assert errors["closed_reason"] == "NOT_OPEN"
    assert HostelRequest.objects.count() == 0


def test_the_default_mode_is_closed():
    from apps.accommodation.models import Settings

    assert Settings.objects.get(pk=1).intake_mode == "CLOSED"


def test_a_nul_in_a_text_field_is_a_400_never_a_500(requests_mode):
    api = signed_in(account(sap="70011114444"))
    for field in (
        "travelling_from",
        "emergency_name",
        "emergency_relation",
        "medical",
        "accessibility",
        "roommates",
    ):
        response = put(api, body(**{field: "ab\x00cd"}))
        assert response.status_code == 400, (field, response.content)
        assert field in response.json()["errors"]
    assert HostelRequest.objects.count() == 0


def test_a_nul_in_the_search_or_the_note_is_a_400_never_a_500(requests_mode):
    admin = signed_in(staff())
    assert admin.get(ADMIN_LIST + "?q=a%00b").status_code == 400
    person_api, row = _request(admin)
    refused = patch(admin, row.pk, {"status": "APPROVED", "note": "ok\x00"})
    assert refused.status_code == 400 and "note" in refused.json()["errors"]


def test_the_dates_stay_inside_the_festival_period_once_it_is_set(requests_mode):
    PlatformSettings.objects.update(
        festival_start_date="2027-02-18", festival_end_date="2027-02-20", provisional_timings=False
    )
    api = signed_in(account(sap="70011115555"))
    early = put(api, body(check_in="2027-02-10", check_out="2027-02-12"))
    assert early.status_code == 400 and "check_in" in early.json()["errors"]
    late = put(api, body(check_in="2027-02-19", check_out="2027-02-25"))
    assert late.status_code == 400 and "check_out" in late.json()["errors"]
    assert (
        put(api, body(check_in="2027-02-17", check_out="2027-02-21")).status_code == 201
    )  # a day either side


def test_a_decision_needs_a_reason_and_the_audit_action_requires_one(requests_mode):
    admin = signed_in(staff())
    _person, row = _request(admin)
    refused = patch(admin, row.pk, {"status": "APPROVED", "note": "  "})
    assert refused.status_code == 400 and "note" in refused.json()["errors"]
    refused = patch(admin, row.pk, {"status": "APPROVED"})
    assert refused.status_code == 400 and "note" in refused.json()["errors"]
    assert AuditAction.ACCOMMODATION_DECIDED in REASON_REQUIRED
    assert patch(admin, row.pk, {"status": "APPROVED", "note": "Hostel B"}).status_code == 200


def test_l1_a_check_in_date_in_the_past_is_refused(requests_mode):
    """Security review L-1 (a fix to Jay Naik's PR #4 code): a stay cannot start before today."""
    from datetime import timedelta

    from django.utils import timezone

    api = signed_in(account(sap="70011116611"))
    yesterday = timezone.localdate() - timedelta(days=1)
    response = put(
        api, body(check_in=yesterday.isoformat(), check_out=(yesterday + timedelta(days=3)).isoformat())
    )
    assert response.status_code == 400 and "check_in" in response.json()["errors"]
    tomorrow = timezone.localdate() + timedelta(days=1)
    ok_body = body(check_in=tomorrow.isoformat(), check_out=(tomorrow + timedelta(days=2)).isoformat())
    assert put(api, ok_body).status_code == 201
