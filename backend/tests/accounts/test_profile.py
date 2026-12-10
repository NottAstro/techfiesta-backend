"""Participant profile editing, through the real endpoint (Phase 2 Task 12; T12-A).

FR-TEAM-50 (a participant edits their own profile), FR-TEAM-52 (name, campus, programme and year apply at once
and are audited), OD-28, SD-26 (`auth-profile` is on the pending-state allowlist), P-1 (participants only),
P-2 interim (pending accounts change direct fields only), P-3 interim (`institution` and `city` are not
editable), P-7 (the audit record names the changed fields and holds no personal value; AUD-01,
NFR-PRIV-3), P-8 (a no-op is refused).

FR-TEAM-52 has no SRS acceptance test and its roster half arrives in Phase 4.6, so its tests are marked
`scope="infrastructure"` (P-9). Campuses are test-only names (SD-13).
"""

from __future__ import annotations

import json

import pytest

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused
from tests.accounts.profile_api import PROFILE, campus_named, patch, signed_in, student

pytestmark = pytest.mark.django_db
NOT_ACCEPTED = "This field is not accepted."
OTHER_CAMPUS = "Test Campus South"


def changes_audited(person: Account) -> list[AuditLog]:
    return list(
        AuditLog.objects.filter(
            target_type="account", target_id=str(person.pk), action=AuditAction.PROFILE_CHANGED
        ).order_by("id")
    )


# --- Direct fields (FR-TEAM-50, FR-TEAM-52) -----------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-50", "FR-TEAM-52", scope="infrastructure")
def test_direct_fields_apply_at_once_are_returned_and_show_in_me():
    person = student()
    api = signed_in(person)
    campus_named(OTHER_CAMPUS)
    response = patch(
        api,
        {
            "name": "Asha V. Verma",
            "phone": "9123456789",
            "program": "MBA",
            "year": "PG",
            "campus": OTHER_CAMPUS,
        },
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True and body["pending"] == []  # pending is always present
    expected = {
        "name": "Asha V. Verma",
        "phone": "9123456789",
        "program": "MBA",
        "year": "PG",
        "campus": OTHER_CAMPUS,
    }
    assert {key: body["account"][key] for key in expected} == expected
    assert api.get("/api/auth/me").json()["account"] == body["account"]  # the same shape as /me
    person.refresh_from_db()
    assert (person.full_name, person.mobile, person.programme, person.year_of_study, person.campus.name) == (
        "Asha V. Verma",
        "9123456789",
        "MBA",
        "PG",
        OTHER_CAMPUS,
    )


@pytest.mark.srs("FR-TEAM-52", "FR-AUD-1", "NFR-PRIV-3", scope="infrastructure")
def test_a_direct_change_is_one_audit_record_naming_the_fields_and_holding_no_value():
    person = student()
    api = signed_in(person)
    patch(api, {"name": "Asha V. Verma", "year": "3", "program": "B.Tech"})  # program unchanged
    (entry,) = changes_audited(person)
    assert entry.actor_id == person.pk and entry.participant_id == person.pk
    assert entry.metadata == {"fields": ["name", "year"]}  # P-7: names only
    stored = json.dumps(entry.metadata) + " ".join(
        str(getattr(entry, column.name)) for column in AuditLog._meta.concrete_fields
    )
    for value in ("Asha Verma", "Asha V. Verma", "B.Tech"):  # old and new personal values, and a non-change
        assert value not in stored


@pytest.mark.srs("FR-TEAM-52", scope="infrastructure")
def test_the_new_values_reach_a_staff_lookup_at_once():
    person = student()
    patch(signed_in(person), {"name": "Zanele Renamed"})
    admin = signed_in(account(role=Role.ADMIN))
    listing = admin.get("/api/admin/accounts?q=Renamed").json()
    assert [row["id"] for row in listing["results"]] == [person.pk]
    assert listing["results"][0]["name"] == "Zanele Renamed"


@pytest.mark.srs("FR-TEAM-18", "FR-TEAM-50", scope="infrastructure")
def test_the_unique_user_id_never_changes():
    person = student()
    before = person.unique_user_id
    patch(signed_in(person), {"name": "Someone Else", "year": "5"})
    assert Account.objects.get(pk=person.pk).unique_user_id == before


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_a_field_sent_with_its_current_value_is_not_a_change():
    person = student()
    api = signed_in(person)
    assert patch(api, {"name": "Asha Verma", "year": "4"}).status_code == 200
    (entry,) = changes_audited(person)
    assert entry.metadata == {"fields": ["year"]}


@pytest.mark.srs("FR-TEAM-50", "FR-TEAM-52", scope="infrastructure")
def test_a_request_that_changes_nothing_is_refused_and_writes_no_audit_record():
    person = student()
    api = signed_in(person)
    for body in ({}, {"name": "Asha Verma"}, {"campusOther": "x"}):
        refused(patch(api, body), 400, "VALIDATION_FAILED")
    assert changes_audited(person) == []


# --- Validation -----------------------------------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-3", "FR-TEAM-50", scope="infrastructure")
@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"name": "A"}, "name"),
        ({"name": ""}, "name"),
        ({"phone": "12345"}, "phone"),
        ({"phone": "5876543210"}, "phone"),  # first digit must be 6-9
        ({"year": "6"}, "year"),
        ({"campus": "Nowhere Campus"}, "campus"),
        ({"campus": "Other"}, "campusOther"),  # OD-14: "Other" needs the typed campus name
    ],
)
def test_invalid_values_are_refused_with_the_field(body, field):
    person = student()
    response = refused(patch(signed_in(person), body), 400, "VALIDATION_FAILED")
    assert field in response["errors"]
    assert Account.objects.get(pk=person.pk).full_name == "Asha Verma"


@pytest.mark.srs("FR-TEAM-3", scope="infrastructure")
def test_an_inactive_campus_is_refused():
    from apps.festival.models import Campus

    person = student()
    Campus.objects.get_or_create(name="Test Campus Closed", defaults={"is_active": False})
    response = refused(patch(signed_in(person), {"campus": "Test Campus Closed"}), 400, "VALIDATION_FAILED")
    assert "campus" in response["errors"]


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_a_phone_with_a_country_code_is_normalised_as_at_signup():
    person = student()
    assert patch(signed_in(person), {"phone": "+91 91234 56789"}).status_code == 200
    assert Account.objects.get(pk=person.pk).mobile == "9123456789"


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
@pytest.mark.parametrize(
    "field", ["institution", "city", "role", "unique_user_id", "state", "security_state", "password", "id"]
)
def test_unknown_and_read_only_fields_are_refused_and_nothing_is_applied(field):
    person = student()
    response = refused(
        patch(signed_in(person), {"name": "Changed Name", field: "x"}), 400, "VALIDATION_FAILED"
    )
    assert response["errors"] == {field: NOT_ACCEPTED}
    assert Account.objects.get(pk=person.pk).full_name == "Asha Verma"  # the whole request is refused


@pytest.mark.srs("FR-TEAM-3", scope="infrastructure")
def test_campus_other_is_accepted_and_ignored_as_at_signup():
    person = student()
    response = patch(signed_in(person), {"name": "Asha V. Verma", "campusOther": "Somewhere"})
    assert response.status_code == 200, response.content
    assert Account.objects.get(pk=person.pk).campus.name == "Test Campus North"


@pytest.mark.srs("FR-TEAM-8", "FR-TEAM-50", scope="infrastructure")
@pytest.mark.parametrize("field", ["campus", "sap"])
def test_an_external_participant_cannot_send_nmims_only_fields(field):
    external = account()  # EXTERNAL
    body = {"name": "Ext Person", field: "Test Campus North" if field == "campus" else "70011113333"}
    response = refused(patch(signed_in(external), body), 400, "VALIDATION_FAILED")
    assert response["errors"] == {field: NOT_ACCEPTED}


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_an_external_participant_edits_the_direct_fields():
    external = account()
    response = patch(signed_in(external), {"name": "Ext Renamed", "year": "3", "program": "BA"})
    assert response.status_code == 200, response.content
    assert response.json()["account"]["campus"] is None
    assert Account.objects.get(pk=external.pk).full_name == "Ext Renamed"


# --- Who may call it (P-1, P-2 interim, SD-26) -----------------------------------------------------------


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
@pytest.mark.parametrize("role", [Role.ADMIN, Role.EVENT_COORDINATOR, Role.VOLUNTEER, Role.VENDOR])
def test_staff_cannot_edit_a_profile_through_this_endpoint(role):
    staff = account(role=role)
    refused(patch(signed_in(staff), {"name": "Staff Rename"}), 403, "FORBIDDEN")
    assert Account.objects.get(pk=staff.pk).full_name == "Test Person"


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_the_endpoint_needs_a_session_and_the_csrf_token_and_takes_patch_only():
    refused(patch(Api(), {"name": "Nobody Here"}), 401, "AUTHENTICATION_REQUIRED")
    api = signed_in(student())
    refused(patch(api, {"name": "Missing Csrf"}, csrf=False), 403, "FORBIDDEN")
    for method in ("get", "post", "put", "delete"):
        response = getattr(api.client, method)(
            PROFILE, content_type="application/json", HTTP_X_CSRFTOKEN=api.token
        )
        assert response.status_code == 405, method


@pytest.mark.srs("FR-TEAM-50", "FR-RBAC-14p", scope="infrastructure")
def test_the_gate_still_refuses_a_restricted_security_state_and_a_suspended_account():
    person = student()
    api = signed_in(person)
    Account.objects.filter(pk=person.pk).update(security_state=SecurityState.FORCE_PASSWORD_RESET)
    refused(patch(api, {"name": "Blocked Edit"}), 403, "PASSWORD_CHANGE_REQUIRED")
    Account.objects.filter(pk=person.pk).update(
        security_state=SecurityState.NONE, state=AccountState.SUSPENDED
    )
    refused(patch(api, {"name": "Blocked Edit"}), 403, "ACCOUNT_NOT_ACTIVE")
    assert Account.objects.get(pk=person.pk).full_name == "Asha Verma"


@pytest.mark.srs("FR-TEAM-50", "OD-12", scope="infrastructure")
@pytest.mark.parametrize(
    ("state", "code"),
    [
        (AccountState.PENDING_OTP, "ACCOUNT_NOT_ACTIVE"),
        # PENDING_APPROVAL is frozen entirely (FR-TEAM-11, SD-101): see test_owner_rulings_cpz.py
        (AccountState.REJECTED, "APPROVAL_REJECTED"),
    ],
)
def test_a_pending_account_edits_direct_fields_but_cannot_start_an_email_or_sap_change(state, code):
    person = student()
    api = signed_in(person)
    Account.objects.filter(pk=person.pk).update(state=state)  # P-2 interim: direct fields only
    assert patch(api, {"name": "Pending Rename"}).status_code == 200
    assert Account.objects.get(pk=person.pk).full_name == "Pending Rename"
    refused(patch(api, {"email": "fresh@example.com", "current": PASSWORD}), 403, code)
    refused(patch(api, {"sap": "70099998888", "current": PASSWORD, "name": "Not Applied"}), 403, code)
    assert Account.objects.get(pk=person.pk).full_name == "Pending Rename"
