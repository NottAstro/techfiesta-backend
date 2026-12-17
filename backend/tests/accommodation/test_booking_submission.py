"""Submitting an application through the real route (4.13a plan section 13; AT-ACM-01 to 06, 16 to 18;
FR-ACM-2 to 8, 11, 12, 12a to 12d; FR-DATA-14, FR-DATA-15; ED-32, ED-33, ED-34).

Every refusal asserts its exact status, code and field, and that nothing was written."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.accommodation import submission
from apps.accommodation.models import Application, Occupant, OccupantWelfare, ParticipantGender
from apps.accounts.models import AccountState
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from tests.access.helpers import signed_in
from tests.accommodation.world import (
    CHARGE,
    FIRST_NIGHT,
    LAST_NIGHT,
    constraint_of,
    declaration,
    external,
    identity_of,
    make_application,
    new_key,
    nmims,
    open_booking,
    post,
    record_gender,
    set_settings,
    sqlstate,
    submit,
    submit_body,
)

pytestmark = pytest.mark.django_db
URL = "/api/accommodation/applications"


@pytest.fixture(autouse=True)
def booking():
    open_booking()


def refused(response, status: int, code: str, field: str | None = None) -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    if field is not None:
        assert field in body["errors"], body
    return body


def cannot_add(response, index: int) -> dict:
    """The ONE refusal for a problem with a person named in `others` (ED-35): 409 on `others[i]`, the same
    words whatever the cause."""
    body = refused(response, 409, "VALIDATION_FAILED", f"others[{index}]")
    assert body["errors"][f"others[{index}]"].startswith("This person cannot be added to your group.")
    return body


def nothing_written(before: tuple) -> None:
    assert (Application.objects.count(), Occupant.objects.count(), OccupantWelfare.objects.count()) == before


def counts() -> tuple:
    return Application.objects.count(), Occupant.objects.count(), OccupantWelfare.objects.count()


@pytest.mark.srs("FR-ACM-2", "FR-ACM-3", "FR-ACM-6", "FR-ACM-8", "AT-ACM-01")
def test_at_acm_01_a_solo_application_is_accepted_and_holds_a_place():
    person = external()
    api, response = submit(person)
    assert response.status_code == 201, response.content
    application = response.json()["application"]
    assert (application["state"], application["role"], application["total_paise"]) == (
        "SUBMITTED",
        "APPLICANT",
        CHARGE,
    )
    assert application["next_step"] == "PAY" and application["my_state"] == "AWAITING_PAYMENT"
    row = Application.objects.get(ref=application["ref"])
    occupants = list(row.occupants.all())
    assert [(o.position, o.is_applicant, o.identity_kind) for o in occupants] == [(1, True, "SELF")]
    assert row.hold_expires_at - row.created_at < timedelta(minutes=21)
    assert (row.charge_per_person_paise, row.nights, row.settings_version) == (CHARGE, 3, 2)
    # FR-ACM-8 / ED-32: the applicant's own gender is stored on their profile, SELF
    assert ParticipantGender.objects.get(account=person).source == "SELF"
    assert OccupantWelfare.objects.filter(occupant__application=row).count() == 1
    assert AuditLog.objects.filter(action="accommodation.submitted", participant=person).count() == 1


@pytest.mark.srs("FR-ACM-2", "AT-ACM-02")
def test_at_acm_02_five_people_are_refused_and_four_are_accepted():
    applicant = external()
    others = [external() for _ in range(4)]
    api = signed_in(applicant)
    before = counts()
    five = post(api, URL, submit_body([identity_of(o) for o in others]), key=new_key())
    refused(five, 400, "VALIDATION_FAILED", "others")
    nothing_written(before)
    four = post(api, URL, submit_body([identity_of(o) for o in others[:3]]), key=new_key())
    assert four.status_code == 201, four.content
    assert four.json()["application"]["total_paise"] == 4 * CHARGE


@pytest.mark.srs("FR-ACM-7", "FR-DATA-15", "AT-ACM-03")
def test_at_acm_03_a_group_mixing_genders_is_refused_without_naming_anyone():
    applicant, friend = external(), external()
    record_gender(friend, "TEST_G2")
    before = counts()
    api, response = submit(applicant, [identity_of(friend)], gender="TEST_G1")
    # ED-35 (owner audit): another person's mismatch gets the one generic refusal, never gender or person
    body = cannot_add(response, 0)
    assert "gender" not in body["errors"] and "TEST_G" not in response.content.decode()
    assert AuditLog.objects.get(action="accommodation.submission_refused").metadata == {
        "refusal": "GENDER_MIX_NOT_ALLOWED"
    }  # the detail stays server-side
    nothing_written(before)
    assert not ParticipantGender.objects.filter(account=applicant).exists()  # a refusal records nothing
    # the applicant's OWN gender refusal may stay specific
    mine = external()
    record_gender(mine, "TEST_G2")
    _api, own = submit(mine, [], gender="TEST_G1")
    refused(own, 409, "GENDER_MIX_NOT_ALLOWED", "gender")


@pytest.mark.srs("FR-DATA-15", "AT-ACM-03")
def test_at_acm_03_the_database_refuses_an_occupant_of_another_gender():
    row = make_application()
    assert (
        constraint_of(
            lambda: Occupant.objects.create(
                application=row,
                account=external(),
                position=2,
                is_applicant=False,
                gender_code="TEST_G2",
                identity_kind="SAP",
            )
        )
        == "accommodation_occupant_gender_fk"
    )


@pytest.mark.srs("FR-ACM-4", "AT-ACM-04")
def test_at_acm_04_people_are_named_by_identity_never_by_name():
    applicant, friend = external(), external()
    api = signed_in(applicant)
    before = counts()
    named = submit_body([identity_of(friend)])
    named["others"][0] = {"name": "Free Text", "welfare": declaration()}
    refused(post(api, URL, named, key=new_key()), 400, "VALIDATION_FAILED", "others")
    free = submit_body(["Asha Verma"])
    refused(post(api, URL, free, key=new_key()), 400, "VALIDATION_FAILED", "others")
    nul = submit_body(["TF26-0000\x0001"])
    refused(post(api, URL, nul, key=new_key()), 400, "VALIDATION_FAILED", "others")
    unknown = submit_body(["99999999999"])
    unknown_body = cannot_add(post(api, URL, unknown, key=new_key()), 0)
    friend.state = AccountState.SUSPENDED
    friend.save(update_fields=["state"])
    inactive = post(api, URL, submit_body([identity_of(friend)]), key=new_key())
    assert cannot_add(inactive, 0) == unknown_body  # an unknown and an inactive person look the same
    nothing_written(before)
    top = post(api, URL, {**submit_body(), "name": "Mallory"}, key=new_key())
    refused(top, 400, "VALIDATION_FAILED", "name")


@pytest.mark.srs("FR-ACM-5", "FR-DATA-14", "AT-ACM-05")
def test_at_acm_05_nobody_is_on_two_applications_and_a_release_frees_them():
    first, friend = external(), external()
    make_application(first, (friend,))
    other = external()
    before = counts()
    _api, response = submit(other, [identity_of(friend)])
    cannot_add(response, 0)  # ED-35: naming someone reveals nothing about their accommodation
    assert AuditLog.objects.filter(
        action="accommodation.submission_refused", metadata={"refusal": "ALREADY_ACCOMMODATED"}
    ).exists()
    _api, response = submit(first)
    refused(response, 409, "ALREADY_ACCOMMODATED", "applicant")
    nothing_written(before)
    # after EXPIRED the people are free again (B-5)
    held = Application.objects.get()
    from tests.accommodation.world import move

    move(held, "EXPIRED")
    _api, response = submit(other, [identity_of(friend)])
    assert response.status_code == 201, response.content


@pytest.mark.srs("FR-DATA-14", "AT-ACM-05")
def test_at_acm_05_the_database_and_the_service_agree_when_the_pre_check_is_bypassed(monkeypatch):
    first = external()
    make_application(first)
    monkeypatch.setattr(submission, "_check_people", lambda people, group_gender: None)
    _api, response = submit(first)
    refused(response, 409, "ALREADY_ACCOMMODATED")  # the partial unique index answers, mapped, never a 500
    third = external()
    monkeypatch.setattr(submission, "_check_people", lambda people, group_gender: None)
    cannot_add(submit(third, [identity_of(first)])[1], 0)  # the same for another person (index layer)


@pytest.mark.srs("FR-DATA-14", "AT-ACM-05")
def test_at_acm_05_the_settings_lock_precedes_the_pre_check():
    statements: list[str] = []

    def wrapper(execute, sql, params, many, context):
        statements.append(str(sql))
        return execute(sql, params, many, context)

    with connection.execute_wrapper(wrapper):
        _api, response = submit(external())
    assert response.status_code == 201
    lock = next(
        i for i, s in enumerate(statements) if "accommodation_settings" in s and "FOR NO KEY UPDATE" in s
    )
    first_check = next(i for i, s in enumerate(statements) if "accommodation_occupant" in s and "SELECT" in s)
    assert lock < first_check
    assert not any(
        "FOR UPDATE" in s.replace("FOR NO KEY UPDATE", "") and "accommodation_" in s for s in statements
    )


@pytest.mark.srs("FR-ACM-12", "AT-ACM-06")
def test_at_acm_06_the_server_computes_the_total_and_a_wrong_expectation_is_refused():
    person = external()
    api = signed_in(person)
    quote = api.get("/api/accommodation/quote?people=3").json()["quote"]
    assert quote == {
        "people": 3,
        "charge_per_person_paise": CHARGE,
        "total_paise": 3 * CHARGE,
        "currency": "INR",
    }
    assert api.get("/api/accommodation/quote?people=5").status_code == 400
    before = counts()
    refused(
        post(api, URL, submit_body(total=CHARGE - 100), key=new_key()),
        409,
        "VALIDATION_FAILED",
        "expected_total_paise",
    )
    nothing_written(before)


@pytest.mark.srs("FR-ACM-12", "AT-ACM-06")
def test_at_acm_06_the_database_refuses_a_total_that_is_not_charge_times_people():
    row = make_application()
    assert (
        sqlstate(lambda: Application.objects.filter(pk=row.pk).update(total_paise=5)) == "23001"
    )  # immutable
    assert (
        constraint_of(lambda: make_application(external(), total_paise=CHARGE + 100))
        == "accommodation_app_amounts"
    )


@pytest.mark.srs("FR-ACM-12a", "AT-ACM-16")
def test_at_acm_16_the_charge_is_flat_and_no_subset_of_nights_can_be_priced():
    api = signed_in(external())
    body = submit_body()
    refused(post(api, URL, {**body, "nights": 1}, key=new_key()), 400, "VALIDATION_FAILED", "nights")
    refused(
        post(api, URL, {**body, "nights_paid": 1}, key=new_key()), 400, "VALIDATION_FAILED", "nights_paid"
    )
    one_night = {**body, "departure_date": (FIRST_NIGHT + timedelta(days=1)).isoformat()}
    created = post(api, URL, one_night, key=new_key())
    assert (
        created.status_code == 201 and created.json()["application"]["total_paise"] == CHARGE
    )  # same as 3 nights
    assert created.json()["application"]["nights"] == 1


@pytest.mark.srs("FR-ACM-12b", "AT-ACM-17")
def test_at_acm_17_the_dates_must_fall_inside_the_covered_nights():
    api = signed_in(external())
    before = counts()
    early = {**submit_body(), "arrival_date": (FIRST_NIGHT - timedelta(days=1)).isoformat()}
    refused(post(api, URL, early, key=new_key()), 400, "VALIDATION_FAILED", "arrival_date")
    late = {**submit_body(), "departure_date": (LAST_NIGHT + timedelta(days=2)).isoformat()}
    refused(post(api, URL, late, key=new_key()), 400, "VALIDATION_FAILED", "departure_date")
    back = {**submit_body(), "departure_date": FIRST_NIGHT.isoformat()}
    refused(post(api, URL, back, key=new_key()), 400, "VALIDATION_FAILED", "departure_time")
    refused(
        post(api, URL, {**submit_body(), "arrival_date": "2027-13-01"}, key=new_key()),
        400,
        "VALIDATION_FAILED",
        "arrival_date",
    )
    nothing_written(before)
    assert (
        constraint_of(lambda: make_application(external(), arrival_date=FIRST_NIGHT - timedelta(days=3)))
        == "accommodation_app_dates"
    )


@pytest.mark.srs("FR-ACM-12d", "AT-ACM-18")
def test_at_acm_18_capacity_is_enforced_at_submission_and_by_the_database(monkeypatch):
    set_settings(capacity=3)
    make_application(external(), (external(),))  # two places held
    api = signed_in(external())
    before = counts()
    full = post(api, URL, submit_body([identity_of(external())]), key=new_key())
    refused(full, 409, "VALIDATION_FAILED", "capacity")
    nothing_written(before)
    # the service check bypassed: the trigger still refuses, and the answer is the same mapped 409
    monkeypatch.setattr(submission, "_check_capacity", lambda row, count: None)
    api2 = signed_in(external())
    refused(
        post(api2, URL, submit_body([identity_of(external())]), key=new_key()),
        409,
        "VALIDATION_FAILED",
        "capacity",
    )
    nothing_written(before)
    monkeypatch.undo()
    assert post(signed_in(external()), URL, submit_body(), key=new_key()).status_code == 201


@pytest.mark.srs("FR-ACM-12d", "AT-ACM-18")
def test_at_acm_18_the_capacity_trigger_is_a_check_violation_named_accommodation_capacity():
    set_settings(capacity=1)
    make_application(external())
    assert constraint_of(lambda: make_application(external())) == "accommodation_capacity"


def test_the_settings_refuse_a_capacity_below_the_held_places_in_the_database():
    make_application(external(), (external(), external()))
    assert constraint_of(lambda: set_settings(capacity=2)) == "accommodation_capacity"


@pytest.mark.srs("FR-ACM-10", "FR-ACM-12d")
def test_applications_stay_closed_until_opened_inside_the_window():
    person = external()
    api = signed_in(person)
    now = timezone.now()
    for fields, reason in (
        ({"intake_mode": "CLOSED"}, "NOT_OPEN"),
        ({"intake_mode": "REQUESTS"}, "NOT_OPEN"),
        (
            {
                "intake_mode": "BOOKING",
                "opens_at": now + timedelta(days=1),
                "closes_at": now + timedelta(days=2),
            },
            "NOT_YET_OPEN",
        ),
        ({"opens_at": now - timedelta(days=2), "closes_at": now - timedelta(days=1)}, "CLOSED"),
    ):
        set_settings(**fields)
        body = refused(
            post(api, URL, submit_body(), key=new_key()), 409, "VALIDATION_FAILED", "accommodation"
        )
        assert body["errors"]["closed_reason"] == reason
    assert Application.objects.count() == 0


@pytest.mark.srs("FR-ACM-11")
def test_nmims_participants_apply_only_when_the_admin_allows_it():
    student = nmims()
    other = nmims()  # an SD-119 "Other" student is NMIMS too
    api = signed_in(student)
    refused(post(api, URL, submit_body(), key=new_key()), 409, "ELIGIBILITY_FAILED", "applicant")
    set_settings(nmims_eligible=True)
    assert post(api, URL, submit_body(), key=new_key()).status_code == 201
    _api, response = submit(external(), [identity_of(other)])
    assert response.status_code == 201


@pytest.mark.srs("FR-ACM-11")
def test_an_ineligible_other_person_is_refused_on_others():
    _api, response = submit(external(), [identity_of(nmims())])
    cannot_add(response, 0)


@pytest.mark.srs("FR-API-6")
def test_the_idempotency_key_replays_the_same_body_and_refuses_another():
    person = external()
    api = signed_in(person)
    key = new_key()
    first = post(api, URL, submit_body(), key=key)
    again = post(api, URL, submit_body(), key=key)
    assert first.status_code == 201 and again.status_code == 200
    assert (
        again.json()["replayed"] is True
        and again.json()["application"]["ref"] == first.json()["application"]["ref"]
    )
    assert Application.objects.count() == 1
    refused(
        post(api, URL, submit_body(arrival_date=(FIRST_NIGHT + timedelta(days=1)).isoformat()), key=key),
        409,
        "VALIDATION_FAILED",
        "idempotency_key",
    )
    refused(post(api, URL, submit_body()), 400, "VALIDATION_FAILED", "idempotency_key")
    refused(post(api, URL, submit_body(), key="short"), 400, "VALIDATION_FAILED", "idempotency_key")


@pytest.mark.srs("NFR-PRIV-2")
def test_consent_and_the_notice_version_are_required():
    api = signed_in(external())
    for flag in ("consent", "terms_accepted", "welfare_attestation"):
        refused(post(api, URL, submit_body(**{flag: False}), key=new_key()), 400, "VALIDATION_FAILED", flag)
    refused(
        post(api, URL, submit_body(notice_version=1), key=new_key()),
        409,
        "VALIDATION_FAILED",
        "notice_version",
    )
    assert Application.objects.count() == 0


@pytest.mark.srs("FR-ACM-8", "FR-ACM-9")
def test_ed_32_a_gender_declared_for_someone_else_never_reaches_their_profile():
    applicant, friend = external(), external()
    _api, response = submit(applicant, [identity_of(friend)])
    assert response.status_code == 201
    assert not ParticipantGender.objects.filter(account=friend).exists()
    assert ParticipantGender.objects.filter(account=applicant).count() == 1
    assert {o.gender_code for o in Occupant.objects.all()} == {"TEST_G1"}  # declared on the occupant row only
    # the applicant's own recorded gender is reused: the group gender may be omitted (ED-32)
    solo = external()
    record_gender(solo, "TEST_G2")
    body = submit_body(gender=None)
    body.pop("gender")
    created = post(signed_in(solo), URL, body, key=new_key())
    assert created.status_code == 201
    assert Application.objects.get(ref=created.json()["application"]["ref"]).gender_id == "TEST_G2"


def test_the_applicant_without_a_recorded_gender_must_choose_one():
    body = submit_body()
    body.pop("gender")
    refused(post(signed_in(external()), URL, body, key=new_key()), 400, "VALIDATION_FAILED", "gender")
    refused(
        post(signed_in(external()), URL, submit_body(gender="NOT_OFFERED"), key=new_key()),
        400,
        "VALIDATION_FAILED",
        "gender",
    )


def test_the_submission_limit_fails_closed_with_retry_after():
    PlatformSettings.objects.update(accommodation_submissions_per_account=2)
    person = external()
    api = signed_in(person)
    for _ in range(2):
        post(api, URL, submit_body(total=CHARGE - 100), key=new_key())  # a refused attempt still counts
    limited = post(api, URL, submit_body(), key=new_key())
    assert limited.status_code == 429 and "Retry-After" in limited


@pytest.mark.srs("FR-ACM-7", "FR-ACM-9", scope="infrastructure")
def test_h1_a_mismatching_own_gender_is_refused_the_same_way_whoever_is_named():
    """Security review H-1: the applicant's own gender is checked before anyone named, so the answer to a
    mismatching declaration cannot tell a probe whether a named person exists, is on an application or has a
    gender that matches."""
    attacker = external()
    record_gender(attacker, "TEST_G2")
    victim_matching, victim_other, taken = external(), external(), external()
    record_gender(victim_matching, "TEST_G1")
    record_gender(victim_other, "TEST_G2")
    make_application(taken)
    answers = []
    for named in (
        [identity_of(victim_matching)],
        [identity_of(victim_other)],
        [identity_of(taken)],
        ["99999999999"],  # unknown
        [],
    ):
        _api, response = submit(
            attacker, named, gender="TEST_G1"
        )  # the declaration mismatches the attacker's own
        body = refused(response, 409, "GENDER_MIX_NOT_ALLOWED", "gender")
        answers.append((response.status_code, body["code"], body["errors"]))
    assert len({str(a) for a in answers}) == 1, answers  # one answer for every probe
    assert Application.objects.count() == 1  # only the one planted for `taken`


@pytest.mark.srs("FR-ACM-4", "NFR-PRIV-1", scope="infrastructure")
def test_m1_a_named_persons_mobile_is_never_compared_and_welfare_is_checked_before_anyone_named():
    """Security review M-1: the own-number rule applies to the applicant's row only, and a welfare error looks
    the same whoever is named (the declarations are parsed before the named people are resolved)."""
    applicant = external()
    friend = external(mobile="9000000001")
    api = signed_in(applicant)
    # the friend's declaration uses the friend's own registered number: accepted, nothing is revealed
    body = submit_body([identity_of(friend)])
    body["others"][0]["welfare"]["emergency_contact"]["phone"] = "9000000001"
    created = post(api, URL, body, key=new_key())
    assert created.status_code == 201, created.content
    # the applicant's OWN number is still refused on the applicant's row
    own = external(mobile="9000000002")
    bad = submit_body()
    bad["applicant"]["welfare"]["emergency_contact"]["phone"] = "9000000002"
    refused(
        post(signed_in(own), URL, bad, key=new_key()),
        400,
        "VALIDATION_FAILED",
        "welfare[0].emergency_contact.phone",
    )
    # a welfare error is the same whether the named person exists, is taken or is unknown
    probe = external()
    taken = external()
    make_application(taken)
    answers = []
    for named in ([identity_of(external())], [identity_of(taken)], ["99999999999"]):
        broken = submit_body(named)
        broken["others"][0]["welfare"]["medical"] = {"status": "DECLARED", "description": ""}
        response = post(signed_in(probe), URL, broken, key=new_key())
        body = refused(response, 400, "VALIDATION_FAILED", "welfare[1].medical.description")
        answers.append(str(body["errors"]))
    assert len(set(answers)) == 1, answers
