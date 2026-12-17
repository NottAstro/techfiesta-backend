"""The participant's side of the booking: config, preference (ED-27), my accommodation, own welfare (ED-33),
the
intake switch (ED-34) and what a participant never sees (FR-ACM-9)."""

from __future__ import annotations

import json

import pytest

from apps.accommodation.models import GenderOption, OccupantWelfare, Settings
from apps.audit.models import AuditLog
from tests.access.helpers import signed_in
from tests.accommodation.world import (
    OTHER_CAMPUS,
    declaration,
    external,
    identity_of,
    make_application,
    move,
    nmims,
    open_booking,
    open_requests,
    post,
    put,
    record_gender,
    staff,
    submit,
)

pytestmark = pytest.mark.django_db
CONFIG = "/api/accommodation/config"
PREF = "/api/accommodation/preference"
ME = "/api/accommodation/me"


@pytest.mark.srs("FR-ACM-12", "FR-ACM-12c", "FR-ACM-18", "NFR-PRIV-2", scope="infrastructure")
def test_the_config_carries_the_price_the_notices_and_the_mode():
    open_booking()
    api = signed_in(external())
    body = api.get(CONFIG).json()["accommodation"]
    assert (body["intake_mode"], body["open"], body["closed_reason"], body["eligible"]) == (
        "BOOKING",
        True,
        None,
        True,
    )
    # 4.13d: no charge or amount anywhere; places are 10 per offered gender
    assert not {"charge_per_person_paise", "currency", "hold_minutes", "non_refundable_notice"} & set(body)
    assert body["places_left"] == 20 and body["welfare_retention_days"] == 30
    assert body["eligibility"]["campuses"] == [OTHER_CAMPUS]
    assert "cash" in body["fee_notice"] and "breakfast" in body["fee_notice"]
    assert body["covered"] == {"first_night": "2027-02-10", "last_night": "2027-02-12", "nights": 3}
    assert body["arrival"] == {"earliest": "2027-02-10", "latest": "2027-02-12"}
    assert body["departure"] == {"earliest": "2027-02-10", "latest": "2027-02-13"}  # same-day (4.13c A1)
    assert body["privacy_notice"]["version"] == 3 and body["welfare_notice"]["attestation"]
    assert [o["code"] for o in body["gender_options"]] == ["TEST_G1", "TEST_G2"]
    assert set(body["gender_options"][0]) == {"code", "label", "full"}


def test_the_default_config_is_closed_and_offers_nothing_invented():
    body = signed_in(external()).get(CONFIG).json()["accommodation"]
    assert (body["intake_mode"], body["open"], body["closed_reason"]) == ("CLOSED", False, "NOT_OPEN")
    assert "charge_per_person_paise" not in body and body["covered"] is None
    assert [o["code"] for o in body["gender_options"]] == ["MALE", "FEMALE"]  # seeded (4.13c A4)


def test_an_nmims_participant_sees_that_they_are_not_eligible():
    open_booking()
    assert signed_in(nmims()).get(CONFIG).json()["accommodation"]["eligible"] is False


@pytest.mark.srs("FR-ACM-1", "AT-ACM-15")
def test_at_acm_15_there_is_no_room_assignment_anywhere_in_the_routes_or_fields():
    from apps.accommodation import models

    names = {
        f.name for m in (models.Application, models.Occupant, models.Settings) for f in m._meta.get_fields()
    }
    assert not {n for n in names if any(w in n for w in ("room", "bed", "block", "allocation"))}
    for entry in _accommodation_routes():
        assert not any(w in entry for w in ("room", "bed", "block", "allocation")), entry


def _accommodation_routes() -> list[str]:
    from apps.accommodation import booking_urls

    return [str(p.pattern) for p in booking_urls.urlpatterns]


@pytest.mark.srs("ED-27", scope="infrastructure")
def test_the_preference_is_kept_changed_and_never_creates_an_application():
    open_booking()
    person = external()
    api = signed_in(person)
    assert api.get(PREF).json() == {"ok": True, "preference": None}
    assert put(api, PREF, {"preference": "YES"}).json()["preference"] == "YES"
    assert put(api, PREF, {"preference": "NO"}).json()["preference"] == "NO"
    assert api.get(PREF).json()["preference"] == "NO"
    assert put(api, PREF, {"preference": "MAYBE"}).status_code == 400
    assert put(api, PREF, {"preference": "YES", "x": 1}).status_code == 400
    from apps.accommodation.models import Application

    assert Application.objects.count() == 0


def test_no_cannot_be_chosen_while_on_an_active_application_and_yes_needs_eligibility():
    open_booking()
    person = external()
    make_application(person)
    api = signed_in(person)
    refused = put(api, PREF, {"preference": "NO"})
    assert refused.status_code == 409 and "answer" in refused.json()["errors"]
    student = signed_in(nmims())
    ineligible = put(student, PREF, {"preference": "YES"})
    assert ineligible.status_code == 409 and ineligible.json()["code"] == "ELIGIBILITY_FAILED"


@pytest.mark.srs("ED-27", scope="infrastructure")
def test_my_accommodation_walks_the_design_states():
    open_booking()
    person = external()
    api = signed_in(person)
    state = lambda: api.get(ME).json()["accommodation"]["state"]  # noqa: E731
    assert state() == "NOT_REQUESTED"
    put(api, PREF, {"preference": "NO"})
    assert state() == "NOT_NEEDED"
    put(api, PREF, {"preference": "YES"})
    assert state() == "INTERESTED"
    row = make_application(person)
    body = api.get(ME).json()["accommodation"]
    # a historic charged row: still readable, and nothing tells the applicant to pay (4.13d)
    assert body["state"] == "AWAITING_PAYMENT" and body["application"]["next_step"] is None
    move(row, "PAID")
    assert state() == "UNDER_REVIEW"
    from apps.accommodation.models import Application

    Application.objects.filter(pk=row.pk).update(
        state="CONFIRMED", confirmed_at=row.paid_at or __import__("django").utils.timezone.now()
    )
    assert state() == "CONFIRMED"


def test_an_expired_and_a_rejected_application_read_as_not_completed_and_rejected():
    open_booking()
    lapsed, rejected = external(), external()
    move(make_application(lapsed), "EXPIRED")
    assert signed_in(lapsed).get(ME).json()["accommodation"]["state"] == "PAYMENT_NOT_COMPLETED"
    row = make_application(rejected)
    move(row, "REJECTED")
    body = signed_in(rejected).get(ME).json()["accommodation"]
    assert body["state"] == "REJECTED" and body["application"]["rejection_reason"] == "Test reason."


def test_a_lapsed_but_unswept_hold_already_reads_as_payment_not_completed(monkeypatch):
    open_booking()
    person = external()
    make_application(person)
    from datetime import timedelta

    from apps.accommodation import clock

    real = clock.instant
    monkeypatch.setattr(clock, "instant", lambda: real() + timedelta(minutes=30))
    assert signed_in(person).get(ME).json()["accommodation"]["state"] == "PAYMENT_NOT_COMPLETED"


@pytest.mark.srs("FR-ACM-9", "ED-32", "ED-33")
def test_no_participant_response_carries_gender_identity_or_welfare():
    open_booking()
    GenderOption.objects.filter(code="TEST_G1").update(label="Zq9LabelOne")
    applicant, friend = external(), external()
    record_gender(applicant)
    api, response = submit(applicant, [identity_of(friend)])
    assert response.status_code == 201
    texts = [
        response.content.decode(),
        api.get(ME).content.decode(),
        api.get("/api/accommodation/applications").content.decode(),
    ]
    ref = response.json()["application"]["ref"]
    texts.append(api.get(f"/api/accommodation/applications/{ref}").content.decode())
    friend_api = signed_in(friend)
    texts += [
        friend_api.get(ME).content.decode(),
        friend_api.get("/api/accommodation/applications").content.decode(),
    ]
    for text in texts:
        for planted in (
            "Zq9LabelOne",
            "TEST_G1",
            friend.email,
            friend.unique_user_id,
            "9123456780",
            "Asha Verma",
            "gender",
        ):
            assert planted not in text.replace('"gender_on_file"', ""), planted
    # an occupant sees the application but not the applicant's private fields
    seen = friend_api.get("/api/accommodation/applications").json()["results"][0]
    assert seen["role"] == "OCCUPANT" and seen["payment"] is None and seen["next_step"] is None


@pytest.mark.srs("ED-33", scope="infrastructure")
def test_an_occupant_reads_and_corrects_only_their_own_welfare_and_it_is_audited():
    open_booking()
    applicant, friend = external(), external()
    api, response = submit(applicant, [identity_of(friend)])
    ref = response.json()["application"]["ref"]
    friend_api = signed_in(friend)
    mine = friend_api.get(f"/api/accommodation/applications/{ref}/welfare/mine")
    assert mine.status_code == 200 and mine["Cache-Control"] == "no-store"
    assert mine.json()["welfare"]["emergency_contact"]["phone"] == "9123456780"
    updated = declaration(
        medical={"status": "DECLARED", "description": "Asthma, carries an inhaler"},
        emergency_contact={"name": "Ravi Kumar", "relationship": "Father", "phone": "+91 98765 43210"},
    )
    done = put(friend_api, f"/api/accommodation/applications/{ref}/welfare/mine", updated)
    assert done.status_code == 200, done.content
    row = OccupantWelfare.objects.get(occupant__account=friend)
    assert (row.medical_status, row.contact_phone, row.entered_by_id) == ("DECLARED", "9876543210", friend.pk)
    assert OccupantWelfare.objects.get(occupant__account=applicant).contact_name == "Asha Verma"  # untouched
    record = AuditLog.objects.get(action="accommodation.welfare_corrected")
    assert "Asthma" not in json.dumps(record.metadata) and "9876543210" not in json.dumps(record.metadata)
    stranger = signed_in(external())
    assert stranger.get(f"/api/accommodation/applications/{ref}/welfare/mine").status_code == 404
    assert put(stranger, f"/api/accommodation/applications/{ref}/welfare/mine", updated).status_code == 404


def test_an_invalid_declaration_is_refused_with_the_path_and_nothing_changes():
    open_booking()
    person = external(mobile="9000000001")
    api, response = submit(person)
    ref = response.json()["application"]["ref"]
    url = f"/api/accommodation/applications/{ref}/welfare/mine"
    bad = [
        ({"medical": {"status": "DECLARED", "description": ""}}, "welfare.medical.description"),
        ({"medical": {"status": "NONE", "description": "x"}}, "welfare.medical.description"),
        (
            {"accessibility": {"status": "DECLARED", "description": "x" * 501}},
            "welfare.accessibility.description",
        ),
        (
            {"emergency_contact": {"name": "A", "relationship": "Mother", "phone": "9123456780"}},
            "welfare.emergency_contact.name",
        ),
        (
            {"emergency_contact": {"name": "Ravi", "relationship": "", "phone": "9123456780"}},
            "welfare.emergency_contact.relationship",
        ),
        (
            {"emergency_contact": {"name": "Ravi", "relationship": "Dad", "phone": "5123456780"}},
            "welfare.emergency_contact.phone",
        ),
        (
            {"emergency_contact": {"name": "Ravi", "relationship": "Dad", "phone": "9000000001"}},
            "welfare.emergency_contact.phone",
        ),  # own number
        (
            {"emergency_contact": {"name": "Ravi\x00", "relationship": "Dad", "phone": "9123456780"}},
            "welfare.emergency_contact.name",
        ),
    ]
    for override, path in bad:
        response = put(api, url, declaration(**override))
        assert response.status_code == 400, (path, response.content)
        assert path in response.json()["errors"], (path, response.json())
    assert OccupantWelfare.objects.get().contact_name == "Asha Verma"


def test_writes_answer_only_in_booking_mode_but_reads_stay_available():
    open_booking()
    person = external()
    api, response = submit(person)
    ref = response.json()["application"]["ref"]
    open_requests()
    refused = put(api, f"/api/accommodation/applications/{ref}/welfare/mine", declaration())
    assert refused.status_code == 409 and refused.json()["errors"]["closed_reason"] == "NOT_OPEN"
    assert api.get(f"/api/accommodation/applications/{ref}").status_code == 200
    assert api.get(ME).json()["accommodation"]["intake_mode"] == "REQUESTS"
    _api2, closed = submit(external())
    assert closed.status_code == 409


def test_a_staff_account_has_no_participant_booking_routes():
    open_booking()
    admin = signed_in(staff())
    for url in (CONFIG, PREF, ME, "/api/accommodation/applications"):
        assert admin.get(url).status_code == 403, url
    assert post(admin, "/api/accommodation/applications", {}).status_code == 403


def test_the_settings_row_is_never_changed_by_a_participant_read():
    open_booking()
    version = Settings.objects.get(pk=1).version
    signed_in(external()).get(CONFIG)
    assert Settings.objects.get(pk=1).version == version
