"""CADO-05 and CADO-06: hardening of Jay Naik's PR #4 hostel list (owner audit requirement). The staff list, a
decision no longer carry gender, medical, accessibility or emergency-contact text; they are served only by a
per-record, audited POST. REQUESTS mode has the same launch gate as BOOKING for its sensitive fields, and the
same retention purge blanks the text."""

from __future__ import annotations

import json
from datetime import date

import pytest

from apps.accommodation import welfare
from apps.accommodation.models import HostelRequest, WelfareAccessNote
from apps.audit.models import AuditLog
from tests.access.helpers import signed_in
from tests.accommodation.test_requests import ADMIN_LIST, body, patch, put
from tests.accommodation.world import constraint_of, open_requests, post, set_mode, set_settings, staff
from tests.accommodation.world import patch as api_patch
from tests.accounts.auth_api import account

pytestmark = pytest.mark.django_db
SENSITIVE = ("gender", "medical", "accessibility", "emergency_name", "emergency_relation", "emergency_phone")


@pytest.fixture(autouse=True)
def requests_mode():
    open_requests()


def made(**overrides) -> HostelRequest:
    person = account(sap="70011119999")
    assert (
        put(signed_in(person), body(medical="Asthma", accessibility="Step-free", **overrides)).status_code
        == 201
    )
    return HostelRequest.objects.get(account=person)


def test_the_staff_list_and_a_decision_carry_none_of_the_sensitive_fields():
    admin = signed_in(staff())
    row = made()
    listed = admin.get(ADMIN_LIST).json()["results"][0]
    for name in SENSITIVE:
        assert name not in listed, name
    assert {"id", "room_type", "check_in", "check_out", "nights", "status", "participant"} <= set(listed)
    decided = patch(admin, row.pk, {"status": "APPROVED", "note": "Hostel B"}).json()["request"]
    assert not any(name in decided for name in SENSITIVE)
    assert "Asthma" not in json.dumps(listed) and "Step-free" not in json.dumps(decided)
    own = signed_in(row.account).get("/api/accommodation/request").json()["request"]
    assert own["medical"] == "Asthma"  # a participant still reads their own record


def test_the_per_record_read_needs_a_purpose_is_audited_with_ids_and_is_never_cached():
    admin = signed_in(staff())
    row = made()
    url = f"{ADMIN_LIST}/{row.pk}/welfare"
    assert admin.get(url).status_code == 405
    for bad in (
        {},
        {"purpose": "CURIOSITY"},
        {"purpose": "EMERGENCY", "note": "x" * 121},
        {"purpose": "EMERGENCY", "x": 1},
    ):
        refused = post(admin, url, bad)
        assert refused.status_code == 400, bad
    assert not AuditLog.objects.filter(action="accommodation.welfare_viewed").exists()
    response = post(admin, url, {"purpose": "ACCOMMODATION_OPERATIONS", "note": "Room planning"})
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    shown = response.json()["request"]
    assert shown["medical"] == "Asthma" and shown["accessibility"] == "Step-free" and shown["emergency_name"]
    record = AuditLog.objects.get(action="accommodation.welfare_viewed")
    assert record.target_type == "hostel_request" and record.participant_id == row.account_id
    assert record.metadata == {"accounts": [row.account_id], "purpose": "ACCOMMODATION_OPERATIONS"}
    assert WelfareAccessNote.objects.get(audit_id=record.audit_id).note == "Room planning"
    assert "Asthma" not in json.dumps(record.metadata)
    assert post(admin, f"{ADMIN_LIST}/999999/welfare", {"purpose": "EMERGENCY"}).status_code == 404


def test_only_an_admin_reads_a_hostel_requests_sensitive_text():
    row = made()
    for api in (signed_in(row.account), signed_in(staff("COIN_MANAGER"))):
        assert post(api, f"{ADMIN_LIST}/{row.pk}/welfare", {"purpose": "EMERGENCY"}).status_code == 403


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_requests_mode_cannot_open_without_the_privacy_approval_and_the_retention_period():
    admin = signed_in(staff())
    set_mode("CLOSED", privacy_approval_ref="", welfare_retention_days=None)
    url = "/api/admin/accommodation/settings"
    from apps.accommodation.models import Settings

    version = Settings.objects.get(pk=1).version
    refused = api_patch(
        admin, url, {"version": version, "reason": "Open requests", "intake_mode": "REQUESTS"}
    )
    assert refused.status_code == 409 and "intake_mode" in refused.json()["errors"]
    assert (
        "PRIVACY_APPROVAL_UNSET" in refused.json()["errors"]["intake_mode"]
        and "RETENTION_UNSET" in refused.json()["errors"]["intake_mode"]
    )
    assert constraint_of(lambda: set_mode("REQUESTS")) == "accommodation_settings_requests_complete"
    shown = admin.get(url).json()["settings"]
    assert shown["requests_blockers"] == ["PRIVACY_APPROVAL_UNSET", "RETENTION_UNSET"]
    done = api_patch(
        admin,
        url,
        {
            "version": version,
            "reason": "Approved memo",
            "privacy_approval_ref": "TEST-APPROVAL",
            "welfare_retention_days": 180,
        },
    )
    assert done.status_code == 200
    opened = api_patch(
        admin, url, {"version": version + 1, "reason": "Open requests", "intake_mode": "REQUESTS"}
    )
    assert opened.status_code == 200 and opened.json()["settings"]["requests_blockers"] == []


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_retention_purge_blanks_a_hostel_requests_sensitive_text_and_audits_each():
    old, fresh = made(check_in="2027-02-17", check_out="2027-02-20"), None
    other = account(sap="70011118888")
    put(signed_in(other), body(medical="Diabetes", check_in="2027-03-20", check_out="2027-03-22"))
    fresh = HostelRequest.objects.get(account=other)
    assert (
        welfare.purge_due(today=date(2027, 3, 25)) == 1
    )  # the stay ended 20 February: 30 days later is 22 March, so only `old`
    old.refresh_from_db()
    fresh.refresh_from_db()
    assert (old.gender, old.medical, old.accessibility, old.emergency_name, old.emergency_phone) == (
        "",
        "",
        "",
        "",
        "",
    )  # review M-3: the gender is blanked too
    assert old.status == "PENDING" and old.check_out.isoformat() == "2027-02-20"  # the request itself stays
    assert fresh.medical == "Diabetes" and fresh.gender == "FEMALE"
    rows = AuditLog.objects.filter(action="accommodation.welfare_purged", target_type="hostel_request")
    assert [r.target_id for r in rows] == [str(old.pk)] and rows[0].metadata == {
        "rows": 1,
        "retention_days": 30,
    }
    assert welfare.purge_due(today=date(2027, 3, 25)) == 0  # nothing left to blank
    set_settings(intake_mode="CLOSED", welfare_retention_days=None)
    assert welfare.purge_due(today=date(2040, 1, 1)) == 0  # fail closed while the period is unset
