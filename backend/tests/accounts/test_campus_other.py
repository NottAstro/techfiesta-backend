"""Campus "Other" with a typed campus name (owner decision 2026-12-10 on OD-14; FR-TEAM-3; SRS §4.5).

An NMIMS student whose campus is not on the Admin-maintained list chooses "Other" and types the campus
name (Team A's `campusOther`). The account then has no `campus` and holds the typed name in `campus_other`;
`/me` answers `campus: "Other"` with `campusOther`. "Other" is a fixed option, never a list entry, so an
Admin cannot name a campus "Other". Campuses here are test-only names (SD-13).
"""

from __future__ import annotations

import pytest
from django.core import mail

from apps.accounts.models import Account, ParticipantType
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival.models import Campus
from tests.accounts.auth_api import TEST_CAMPUS, Api, account, campus, nmims_body, refused
from tests.accounts.profile_api import campus_named, patch, signed_in, student
from tests.accounts.test_identity_schema import CHECK_VIOLATION, _account, _sqlstate

pytestmark = pytest.mark.django_db
SIGNUP_URL = "/api/auth/signup/nmims"
TYPE_IT = "Type your campus name."


@pytest.fixture(autouse=True)
def _campus():
    campus()


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


# --- Sign-up --------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-3", "FR-TEAM-4", scope="infrastructure")
@pytest.mark.parametrize("choice", ["Other", "other", " OTHER "])
def test_other_with_a_typed_name_signs_up_with_no_listed_campus(choice, sent):
    body = nmims_body(campus=choice, campusOther="  NMIMS Bengaluru Campus ")
    response = sent(lambda: Api().post(SIGNUP_URL, body))
    assert response.status_code == 201, response.content
    created = Account.objects.get(email=body["email"])
    assert (created.campus_id, created.campus_other) == (None, "NMIMS Bengaluru Campus")
    assert mail.outbox  # the OTP went out as for any NMIMS sign-up


@pytest.mark.srs("FR-TEAM-3", "FR-API-29", "NFR-SEC-6", scope="infrastructure")
@pytest.mark.parametrize(
    ("typed", "message"),
    [
        (None, TYPE_IT),  # not sent at all
        ("", TYPE_IT),
        ("   ", TYPE_IT),
        ("X", TYPE_IT),  # at least two characters, as the form asks
        ("A" * 101, "Must be at most 100 characters."),
        ("Campus\x07Name", "Must not contain control characters."),
    ],
)
def test_other_needs_a_typed_campus_name(typed, message):
    body = nmims_body(campus="Other")
    if typed is None:
        body.pop("campusOther")
    else:
        body["campusOther"] = typed
    response = refused(Api().post(SIGNUP_URL, body), 400, "VALIDATION_FAILED")
    assert response["errors"] == {"campusOther": message}
    assert not Account.objects.exists()


@pytest.mark.srs("FR-TEAM-3", scope="infrastructure")
def test_typing_the_name_of_a_listed_campus_files_the_student_under_that_campus(sent):
    body = nmims_body(campus="Other", campusOther=TEST_CAMPUS.upper())
    assert sent(lambda: Api().post(SIGNUP_URL, body)).status_code == 201
    created = Account.objects.get(email=body["email"])
    assert (created.campus.name, created.campus_other) == (TEST_CAMPUS, "")


@pytest.mark.srs("FR-TEAM-3", scope="infrastructure")
def test_a_typed_name_sent_with_a_listed_campus_is_ignored(sent):
    body = nmims_body(campusOther="Somewhere Else")
    assert sent(lambda: Api().post(SIGNUP_URL, body)).status_code == 201
    created = Account.objects.get(email=body["email"])
    assert (created.campus.name, created.campus_other) == (TEST_CAMPUS, "")


# --- What the account shows (FR-API-12) -----------------------------------------------------------------


@pytest.mark.srs("FR-API-12", scope="infrastructure")
def test_me_answers_other_with_the_typed_name_and_a_listed_campus_with_an_empty_one():
    other = student(sap="70011110001")
    Account.objects.filter(pk=other.pk).update(campus=None, campus_other="NMIMS Bengaluru Campus")
    listed = student(sap="70011110002")
    shown = signed_in(other).get("/api/auth/me").json()["account"]
    assert (shown["campus"], shown["campusOther"]) == ("Other", "NMIMS Bengaluru Campus")
    shown = signed_in(listed).get("/api/auth/me").json()["account"]
    assert (shown["campus"], shown["campusOther"]) == (TEST_CAMPUS, "")


# --- Profile (FR-TEAM-50, FR-TEAM-52) -------------------------------------------------------------------


def _profile_changes(person: Account) -> list[AuditLog]:
    return list(
        AuditLog.objects.filter(participant=person, action=AuditAction.PROFILE_CHANGED).order_by(
            "created_at", "id"
        )
    )


@pytest.mark.srs("FR-TEAM-50", "FR-TEAM-52", "NFR-PRIV-3", scope="infrastructure")
def test_a_student_moves_to_other_renames_it_and_moves_back_each_audited_without_the_value():
    person = student()
    api = signed_in(person)

    response = patch(api, {"campus": "Other", "campusOther": "NMIMS Bengaluru Campus"})
    assert response.status_code == 200, response.content
    assert (response.json()["account"]["campus"], response.json()["account"]["campusOther"]) == (
        "Other",
        "NMIMS Bengaluru Campus",
    )
    person.refresh_from_db()
    assert (person.campus_id, person.campus_other) == (None, "NMIMS Bengaluru Campus")

    assert patch(api, {"campus": "Other", "campusOther": "NMIMS Bangalore Campus"}).status_code == 200
    person.refresh_from_db()
    assert person.campus_other == "NMIMS Bangalore Campus"

    campus_named("Test Campus South")
    assert patch(api, {"campus": "Test Campus South", "campusOther": ""}).status_code == 200
    person.refresh_from_db()
    assert (person.campus.name, person.campus_other) == ("Test Campus South", "")

    rows = _profile_changes(person)
    assert [row.metadata["fields"] for row in rows] == [["campus"], ["campus"], ["campus"]]
    assert not any("Bengaluru" in str(row.metadata) or "Bangalore" in str(row.metadata) for row in rows)


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_sending_the_same_other_name_again_is_not_a_change():
    person = student()
    Account.objects.filter(pk=person.pk).update(campus=None, campus_other="NMIMS Bengaluru Campus")
    response = refused(
        patch(signed_in(person), {"campus": "Other", "campusOther": "NMIMS Bengaluru Campus"}),
        400,
        "VALIDATION_FAILED",
    )
    assert response["message"]  # P-8: a no-op is refused
    assert not _profile_changes(person)


@pytest.mark.srs("FR-TEAM-50", "FR-API-29", scope="infrastructure")
def test_other_without_a_typed_name_is_refused_in_the_profile_too():
    person = student()
    response = refused(patch(signed_in(person), {"campus": "Other"}), 400, "VALIDATION_FAILED")
    assert response["errors"] == {"campusOther": TYPE_IT}
    person.refresh_from_db()
    assert (person.campus.name, person.campus_other) == (TEST_CAMPUS, "")


# --- Database rules -------------------------------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-3", scope="infrastructure")
def test_only_an_nmims_account_without_a_listed_campus_may_hold_a_typed_campus_name():
    listed = Campus.objects.create(name="Test Campus A")
    assert _account(campus_other="NMIMS Bengaluru Campus").campus_other == "NMIMS Bengaluru Campus"
    assert _sqlstate(lambda: _account(campus=listed, campus_other="Somewhere")) == CHECK_VIOLATION
    assert (
        _sqlstate(lambda: _account(participant_type=ParticipantType.EXTERNAL, campus_other="Somewhere"))
        == CHECK_VIOLATION
    )
    assert account().campus_other == ""  # every other account: empty
