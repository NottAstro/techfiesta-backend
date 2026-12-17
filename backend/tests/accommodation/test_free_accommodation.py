"""Free accommodation (owner decision of 17 December 2026, 22:14 IST; proposed v1.5 erratum, recorded in
docs/phase-4/4.13d-FREE-ACCOMMODATION-RECORD.md): no payment is taken, no amount is computed, places are
counted per gender in persons, and the eligible university campuses are chosen by an Admin."""

from __future__ import annotations

import importlib
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.accommodation import expiry, welfare
from apps.accommodation.models import Application, GenderOption, HostelRequest, OccupantWelfare, Settings
from apps.accommodation.verify import problems
from apps.audit.models import AuditLog
from apps.festival.models import Campus
from apps.notifications.models import EmailLog
from apps.payments.models import Payment
from tests.access.helpers import signed_in
from tests.accommodation.world import (
    FIRST_NIGHT,
    LAST_NIGHT,
    constraint_of,
    declaration,
    external,
    make_application,
    nmims,
    open_booking,
    open_requests,
    other_campus,
    patch,
    post,
    record_gender,
    set_capacity,
    set_settings,
    sqlstate,
    staff,
    submit,
    submit_body,
)
from tests.payments.helpers import new_key
from tests.payments.helpers import post as pay_post
from tests.payments.helpers import signed_in as payment_client

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
URL = "/api/accommodation/applications"
CONFIG = "/api/accommodation/config"
SETTINGS = "/api/admin/accommodation/settings"
OPTIONS = "/api/admin/accommodation/gender-options"
ADMIN_APPS = "/api/admin/accommodation/applications"


@pytest.fixture(autouse=True)
def booking():
    open_booking()


def row_of(response) -> Application:
    assert response.status_code == 201, response.content
    return Application.objects.get(ref=response.json()["application"]["ref"])


def sent(template: str, ref: str) -> int:
    return EmailLog.objects.filter(template=template, purpose=ref).count()


# --- no payment, no amount ----------------------------------------------------------------------------------


def test_an_application_is_confirmed_without_any_payment_step_and_without_any_amount():
    other = external()
    _, response = submit(external(), (other.unique_user_id,))
    row = row_of(response)
    assert (row.state, row.charge_per_person_paise, row.total_paise, row.paid_at, row.hold_expires_at) == (
        "CONFIRMED",
        None,
        None,
        None,
        None,
    )
    assert row.group_no is not None and Payment.objects.count() == 0
    body = response.json()["application"]
    assert (body["my_state"], body["next_step"], body["total_paise"], body["payment"]) == (
        "CONFIRMED",
        None,
        None,
        None,
    )
    assert sent("accommodation_confirmed", row.ref) == 2 and sent("accommodation_paid", row.ref) == 0
    assert problems() == []


def test_with_review_on_the_application_waits_for_staff_never_expires_and_is_then_confirmed():
    set_settings(review_required=True)
    person, boss = external(), staff()
    _, response = submit(person)
    row = row_of(response)
    assert row.state == "SUBMITTED" and sent("accommodation_paid", row.ref) == 1
    body = response.json()["application"]
    assert (body["my_state"], body["next_step"]) == ("UNDER_REVIEW", "UNDER_REVIEW")
    assert expiry.expire_due() == 0
    assert problems() == []
    assert post(signed_in(boss), f"{ADMIN_APPS}/{row.ref}/confirm").status_code == 200
    row.refresh_from_db()
    assert row.state == "CONFIRMED" and row.confirmed_by_id == boss.pk and row.paid_at is None


def test_with_review_on_an_admin_may_reject_a_free_application():
    set_settings(review_required=True)
    _, response = submit(external())
    row = row_of(response)
    refused = post(signed_in(staff()), f"{ADMIN_APPS}/{row.ref}/reject", {"reason": "No room for this date."})
    assert refused.status_code == 200, refused.content
    row.refresh_from_db()
    assert row.state == "REJECTED" and sent("accommodation_rejected", row.ref) == 1
    assert not row.occupants.filter(released_at__isnull=True).exists()


def test_the_database_refuses_the_direct_edges_for_a_charged_historic_row():
    row = make_application(external())
    now = timezone.now()
    assert (
        sqlstate(
            lambda: Application.objects.filter(pk=row.pk).update(
                state="CONFIRMED", paid_at=now, confirmed_at=now
            )
        )
        == "23001"
    )


def test_a_free_row_can_never_be_marked_paid():
    set_settings(review_required=True)
    _, response = submit(external())
    row = row_of(response)
    assert sqlstate(
        lambda: Application.objects.filter(pk=row.pk).update(state="PAID", paid_at=timezone.now())
    ) in ("23001", "23514")


def test_the_client_cannot_send_an_amount_and_there_is_no_quote_route():
    api, response = submit(external(), expected_total_paise=0)
    assert response.status_code == 400 and "expected_total_paise" in response.json()["errors"]
    assert api.get("/api/accommodation/quote?people=1").status_code == 404


@pytest.mark.parametrize("historic", [False, True])
def test_no_accommodation_payment_can_be_started(historic):
    person = external()
    if historic:
        ref = make_application(person).ref  # a charged, unpaid row from before this change
    else:
        set_settings(review_required=True)
        ref = row_of(submit(person)[1]).ref
    response = pay_post(
        payment_client(person),
        "/api/payments/initiate",
        {"target_type": "ACCOMMODATION_APPLICATION", "target_id": ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert response.status_code == 409, response.content
    assert Payment.objects.count() == 0


def test_the_fee_wording_depends_on_who_applies():
    for person, cash in ((external(), True), (nmims(), False)):
        api = signed_in(person)
        set_settings(nmims_eligible=True)
        config = api.get(CONFIG).json()["accommodation"]
        assert "charge_per_person_paise" not in config and "non_refundable_notice" not in config
        assert ("warden" in config["fee_notice"]) is cash
        if cash:
            assert all(w in config["fee_notice"] for w in ("cash", "breakfast", "lunch", "dinner"))


# --- eligibility by campus ----------------------------------------------------------------------------------


def test_only_students_of_the_chosen_campuses_may_apply():
    set_settings(nmims_eligible=True)
    host = Campus.objects.create(name="Test Host Campus")
    hosted = nmims()
    type(hosted).objects.filter(pk=hosted.pk).update(campus=host)
    hosted.refresh_from_db()
    _, refused = submit(hosted)
    assert refused.status_code == 409 and refused.json()["code"] == "ELIGIBILITY_FAILED"
    _, accepted = submit(nmims())
    assert accepted.status_code == 201, accepted.content


def test_an_admin_chooses_the_campuses_and_unknown_ones_are_refused():
    boss = signed_in(staff())
    campus = Campus.objects.create(name="Test Third Campus")
    version = Settings.objects.get(pk=1).version
    bad = patch(boss, SETTINGS, {"version": version, "reason": "r", "eligible_campus_ids": [999999]})
    assert bad.status_code == 400 and "eligible_campus_ids" in bad.json()["errors"]
    ok = patch(boss, SETTINGS, {"version": version, "reason": "r", "eligible_campus_ids": [campus.pk]})
    assert ok.status_code == 200, ok.content
    body = ok.json()["settings"]
    assert body["eligible_campus_ids"] == [campus.pk]
    assert {"id": campus.pk, "name": "Test Third Campus", "is_active": True} in body["campuses"]
    assert AuditLog.objects.filter(action="accommodation.settings_changed").count() == 1


# --- capacity per gender ------------------------------------------------------------------------------------


def test_each_gender_has_its_own_limit_counted_in_persons():
    set_capacity(2, "TEST_G1")
    set_capacity(1, "TEST_G2")
    pair = external()
    assert submit(external(), (pair.unique_user_id,))[1].status_code == 201
    _, full = submit(external())
    assert full.status_code == 409 and "capacity" in full.json()["errors"]
    assert submit(external(), gender="TEST_G2")[1].status_code == 201
    _, second = submit(external(), gender="TEST_G2")
    assert second.status_code == 409


def test_a_group_larger_than_what_is_left_is_refused_whole():
    set_capacity(1, "TEST_G1")
    friend = external()
    record_gender(friend)
    _, response = submit(external(), (friend.unique_user_id,))
    assert response.status_code == 409 and "capacity" in response.json()["errors"]
    assert Application.objects.count() == 0


def test_the_database_enforces_the_limit_of_each_gender():
    set_capacity(1, "TEST_G1")
    make_application(external())
    assert constraint_of(lambda: make_application(external())) == "accommodation_capacity"
    assert constraint_of(lambda: make_application(external(), gender_id="TEST_G2")) == ""


def test_an_unset_limit_accepts_nobody_and_blocks_opening():
    set_capacity(None, "TEST_G2")
    assert (
        constraint_of(lambda: make_application(external(), gender_id="TEST_G2")) == "accommodation_capacity"
    )
    body = signed_in(staff()).get(SETTINGS).json()["settings"]
    assert body["booking_blockers"] == ["CAPACITY_UNSET"]
    _, response = submit(external())
    assert response.status_code == 409 and response.json()["errors"]["closed_reason"] == "NOT_OPEN"


def test_a_limit_cannot_be_lowered_below_what_is_accepted():
    boss = signed_in(staff())
    friend = external()
    assert submit(external(), (friend.unique_user_id,))[1].status_code == 201
    option = GenderOption.objects.get(pk="TEST_G1")
    low = patch(boss, f"{OPTIONS}/TEST_G1", {"version": option.version, "capacity": 1, "reason": "r"})
    assert low.status_code == 409 and "capacity" in low.json()["errors"], low.content
    assert constraint_of(lambda: set_capacity(1, "TEST_G1")) == "accommodation_capacity"
    assert constraint_of(lambda: set_capacity(None, "TEST_G1")) == "accommodation_capacity"
    unexplained = patch(boss, f"{OPTIONS}/TEST_G1", {"version": option.version, "capacity": 2})
    assert unexplained.status_code == 400 and "reason" in unexplained.json()["errors"]
    ok = patch(boss, f"{OPTIONS}/TEST_G1", {"version": option.version, "capacity": 2, "reason": "Block A"})
    assert ok.status_code == 200, ok.content
    listed = {o["code"]: o for o in boss.get(OPTIONS).json()["results"]}
    assert (listed["TEST_G1"]["capacity"], listed["TEST_G1"]["held"], listed["TEST_G1"]["free"]) == (2, 2, 0)


def test_no_charge_and_no_total_capacity_are_needed_to_open():
    set_settings(intake_mode="CLOSED")
    boss = signed_in(staff())
    row = Settings.objects.get(pk=1)
    assert row.charge_per_person_paise is None and row.capacity is None
    opened = patch(boss, SETTINGS, {"version": row.version, "reason": "r", "intake_mode": "BOOKING"})
    assert opened.status_code == 200, opened.content
    for field, value in (("charge_per_person_paise", 100), ("capacity", 5)):
        response = patch(boss, SETTINGS, {"version": row.version + 1, "reason": "r", field: value})
        assert response.status_code == 400 and field in response.json()["errors"]


# --- the warden export, reports -----------------------------------------------------------------------------


def test_reconciliation_does_not_count_a_free_application_as_open_money():
    from apps.reconciliation.checks import _accommodation

    set_settings(review_required=True)
    row_of(submit(external())[1])
    assert _accommodation().status.value == "PASS"


# --- the travel city of the older hostel request (security review I-1) --------------------------------------


def hostel_request(person, **fields):
    values = {
        "account": person,
        "gender": "MALE",
        "room_type": "AC",
        "check_in": FIRST_NIGHT,
        "check_out": LAST_NIGHT,
        "arrival": "MORNING",
        "travel_mode": "BUS",
        "travelling_from": "Plantedville",
        "emergency_name": "Asha Verma",
        "emergency_relation": "Mother",
        "emergency_phone": "9123456780",
        "food": "VEG",
    }
    values.update(fields)
    return HostelRequest.objects.create(**values)


def test_the_travel_city_is_not_in_the_admin_list_or_search_but_is_in_the_audited_read():
    open_requests()
    request = hostel_request(external())
    boss = signed_in(staff())
    listed = boss.get("/api/admin/accommodation/requests")
    assert listed.status_code == 200 and listed.json()["count"] == 1
    assert b"Plantedville" not in listed.content and b"travelling_from" not in listed.content
    assert boss.get("/api/admin/accommodation/requests?q=Plantedville").json()["count"] == 0
    read = post(
        boss,
        f"/api/admin/accommodation/requests/{request.pk}/welfare",
        {"purpose": "ACCOMMODATION_OPERATIONS"},
    )
    assert read.json()["request"]["travelling_from"] == "Plantedville"


def test_retention_blanks_the_travel_city_even_when_it_is_the_only_text_left():
    set_settings(welfare_retention_days=1)
    today = timezone.localdate()
    request = hostel_request(
        external(),
        check_in=today - timedelta(days=10),
        check_out=today - timedelta(days=9),
        gender="",
        emergency_name="",
        emergency_relation="",
        emergency_phone="",
    )
    assert welfare.purge_due() == 1
    request.refresh_from_db()
    assert request.travelling_from == ""


# --- migration ----------------------------------------------------------------------------------------------


def test_the_reverse_of_the_migration_refuses_while_free_rows_exist():
    migration = importlib.import_module("apps.accommodation.migrations.0010_free_accommodation")
    set_settings(intake_mode="CLOSED")
    for code in list(GenderOption.objects.filter(capacity__isnull=False).values_list("code", flat=True)):
        set_capacity(None, code)
    set_settings(eligible_campus_ids=[])

    class Editor:
        pass

    editor = Editor()
    editor.connection = connection
    migration.refuse_reverse_while_values_exist(None, editor)  # nothing new stored: allowed
    set_settings(eligible_campus_ids=[other_campus().pk])
    with pytest.raises(RuntimeError, match="0010"):
        migration.refuse_reverse_while_values_exist(None, editor)


def test_a_declaration_keeps_its_city_for_the_free_flow():
    _, response = submit(external(), applicant={"welfare": declaration(travelling_from="Plantedville")})
    row = row_of(response)
    assert OccupantWelfare.objects.get(occupant__application=row).travelling_from == "Plantedville"


# --- owner decisions D7 and F5 (17 December 2026, 22:55): the approved wording ------------------------------

ENTRY_NOTICE = (
    "Please bring your student ID card and your Aadhaar card (or another government photo ID such as a "
    "driving licence) when you visit. You need them to enter the campus."
)
APPROVED_TERMS = (
    "Accommodation is free for NMIMS students from other campuses. External students pay the warden in "
    "cash. Food is included. Your emergency contact and health details are seen only by authorised staff."
)


@pytest.mark.parametrize("who", [external, nmims])
def test_the_form_and_both_emails_carry_the_campus_entry_notice_and_the_form_the_terms(who):
    from django.core import mail

    from apps.notifications import service

    person = who()
    set_settings(nmims_eligible=True)
    config = signed_in(person).get(CONFIG).json()["accommodation"]
    assert config["campus_entry_notice"] == ENTRY_NOTICE
    assert config["terms_text"] == APPROVED_TERMS
    set_settings(review_required=True)
    row = row_of(submit(person)[1])
    post(signed_in(staff()), f"{ADMIN_APPS}/{row.ref}/confirm")
    sent = EmailLog.objects.filter(template__in=("accommodation_paid", "accommodation_confirmed"))
    assert sorted(e.template for e in sent) == ["accommodation_confirmed", "accommodation_paid"]
    for email in sorted(sent, key=lambda e: e.template, reverse=True):
        assert service.deliver(email.pk) == "SENT"
        body = " ".join(mail.outbox[-1].body.split())
        assert ENTRY_NOTICE in body, email.template


@pytest.mark.parametrize("review", [False, True])
def test_everyone_named_on_a_booking_is_told_and_the_email_carries_no_health_or_contact_value(review):
    """Mutation caught: no notice, one sent to the applicant, one only when review is off, or a value from the
    declaration in the text."""
    from django.core import mail

    from apps.notifications import service

    set_settings(review_required=review)
    applicant, first, second = external(), external(), external()
    planted = declaration(
        medical={"status": "DECLARED", "description": "MEDMARK asthma"},
        accessibility={"status": "DECLARED", "description": "ACCMARK ramp"},
    )
    others = [{"identity": p.unique_user_id, "welfare": planted} for p in (first, second)]
    body = submit_body(applicant={"welfare": planted})
    body["others"] = others
    row = row_of(post(signed_in(applicant), URL, body, key=new_key()))
    notices = EmailLog.objects.filter(template="accommodation_added")
    assert sorted(n.account_id for n in notices) == sorted([first.pk, second.pk])
    assert {n.purpose for n in notices} == {row.ref}
    for notice in notices:
        assert service.deliver(notice.pk) == "SENT"
        text = " ".join((mail.outbox[-1].subject + " " + mail.outbox[-1].body).split())
        for part in (row.ref, "health information", "correct it", "contact the organisers"):
            assert part in text, part
        for value in ("MEDMARK", "ACCMARK", "Asha Verma", "9123456780", "Pune"):
            assert value not in text, value


def test_a_booking_for_one_person_sends_no_added_notice():
    submit(external())
    assert not EmailLog.objects.filter(template="accommodation_added").exists()
