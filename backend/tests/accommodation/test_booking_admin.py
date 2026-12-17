"""The Admin's review of paid bookings (4.13a; FR-ACM-9, 13, 15, 16, 17, 19; AT-ACM-10, 10b; ED-32, ED-33).

Gender and every personal field appear only in the Admin detail; welfare only on its own audited endpoint."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.accommodation.models import (
    Application,
    Occupant,
    OccupantWelfare,
    ParticipantGender,
    WelfareAccessNote,
)
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.access.helpers import signed_in
from tests.accommodation.world import (
    external,
    make_application,
    move,
    nmims,
    open_booking,
    post,
    record_gender,
    staff,
)
from tests.accounts.auth_api import account

pytestmark = pytest.mark.django_db
BASE = "/api/admin/accommodation/applications"


@pytest.fixture(autouse=True)
def booking():
    open_booking()


def refused(response, status: int, code: str, field: str) -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["code"] == code and field in body["errors"], body
    return body


def test_the_list_filters_searches_and_reports_the_capacity():
    admin = signed_in(staff())
    a, b = external(), external()
    one = make_application(a)
    move(make_application(b), "PAID")
    body = admin.get(BASE).json()
    assert body["count"] == 2 and body["capacity"] == {"capacity": 20, "booked": 1, "held": 1, "free": 18}
    assert {r["ref"] for r in body["results"]} == {one.ref, Application.objects.exclude(pk=one.pk).get().ref}
    row = body["results"][0]
    assert set(row) >= {
        "ref",
        "state",
        "applicant",
        "occupant_count",
        "total_paise",
        "created_at",
        "payment_state",
    }
    assert "gender" not in row and row["payment_state"] == "NONE"  # review M-2: no gender in a bulk list
    assert "TEST_G" not in json.dumps(body)
    assert admin.get(BASE + "?state=PAID").json()["count"] == 1
    assert admin.get(BASE + f"?q={one.ref}").json()["count"] == 1
    assert admin.get(BASE + f"?q={a.unique_user_id}").json()["count"] == 1
    assert admin.get(BASE + f"?q={b.email[:6]}").json()["count"] >= 1
    assert admin.get(BASE + "?payment_state=NONE").json()["count"] == 2
    assert admin.get(BASE + "?payment_state=SUCCESS").json()["count"] == 0
    assert admin.get(BASE + "?q=a%00b").status_code == 400
    assert admin.get(BASE + "?state=BOGUS").status_code == 400
    assert admin.get(BASE + "?payment_state=BOGUS").status_code == 400
    assert admin.get(BASE + "?page=0").status_code == 400
    assert admin.get(BASE + "?gender=TEST_G1").json()["count"] == 2  # no gender filter exists: ignored


@pytest.mark.srs("FR-ACM-9", "FR-ACM-13", "ED-32", scope="infrastructure")
def test_the_detail_shows_each_person_and_the_gender_only_to_an_admin():
    admin = signed_in(staff())
    applicant, friend, student = external(institution_name="Test College"), external(), nmims()
    record_gender(applicant, "TEST_G1")
    row = make_application(applicant, (friend,))
    detail = admin.get(f"{BASE}/{row.ref}").json()["application"]
    assert detail["gender"] == {"code": "TEST_G1", "label": "Test group one"}
    first, second = detail["people"]
    assert (
        first["recorded_gender_source"] == "SELF"
        and second["recorded_gender_source"] == "DECLARED_ON_APPLICATION"
    )
    assert first["college"] == "Test College" and first["id_document"] == {"available": False}
    assert set(first) >= {
        "account_id",
        "full_name",
        "unique_user_id",
        "sap_id",
        "mobile",
        "email",
        "identity_kind",
        "is_applicant",
    }
    assert detail["covered"]["first_night"] == "2027-02-10" and detail["consent"]["notice_version"] == 1
    assert detail["payments"] == [] and detail["rejection"] is None and detail["expired_at"] is None
    nmims_row = make_application(student)
    nmims_detail = admin.get(f"{BASE}/{nmims_row.ref}").json()["application"]
    assert "id_document" not in nmims_detail["people"][0]  # only an EXTERNAL person has an uploaded ID
    assert admin.get(f"{BASE}/AC-00000000").status_code == 404
    assert admin.get(f"{BASE}/nope").status_code == 404


@pytest.mark.srs("FR-ACM-15", "AT-ACM-07", scope="infrastructure")
def test_confirm_needs_a_paid_application_and_emails_every_occupant_once():
    admin = signed_in(staff())
    applicant, friend = external(), external()
    row = make_application(applicant, (friend,))
    refused(post(admin, f"{BASE}/{row.ref}/confirm"), 409, "VALIDATION_FAILED", "state")  # SUBMITTED: no
    move(row, "PAID")
    done = post(admin, f"{BASE}/{row.ref}/confirm")
    assert done.status_code == 200 and "replayed" not in done.json()
    assert Application.objects.get(pk=row.pk).state == "CONFIRMED"
    emails = EmailLog.objects.filter(template="accommodation_confirmed", purpose=row.ref)
    assert sorted(emails.values_list("recipient", flat=True)) == sorted([applicant.email, friend.email])
    again = post(admin, f"{BASE}/{row.ref}/confirm")
    assert again.json()["replayed"] is True and emails.count() == 2
    assert AuditLog.objects.filter(action="accommodation.confirmed").count() == 1


@pytest.mark.srs("FR-ACM-16", "FR-ACM-19", "AT-ACM-10")
@pytest.mark.parametrize("start", ["PAID", "CONFIRMED"])
def test_at_acm_10_a_rejection_records_the_reason_releases_the_people_and_emails_the_applicant(start):
    admin = signed_in(staff())
    applicant, friend = external(), external()
    row = make_application(applicant, (friend,), state=start)
    refused(post(admin, f"{BASE}/{row.ref}/reject", {}), 400, "VALIDATION_FAILED", "reason")
    refused(post(admin, f"{BASE}/{row.ref}/reject", {"reason": "  "}), 400, "VALIDATION_FAILED", "reason")
    done = post(admin, f"{BASE}/{row.ref}/reject", {"reason": "The uploaded ID did not match."})
    assert done.status_code == 200, done.content
    stored = Application.objects.get(pk=row.pk)
    assert (stored.state, stored.rejection_reason) == ("REJECTED", "The uploaded ID did not match.")
    assert not Occupant.objects.filter(application=row, released_at__isnull=True).exists()
    mails = EmailLog.objects.filter(template="accommodation_rejected")
    assert [m.recipient for m in mails] == [applicant.email] and mails[0].purpose == row.ref
    record = AuditLog.objects.get(action="accommodation.rejected")
    assert record.reason == "The uploaded ID did not match."
    assert post(admin, f"{BASE}/{row.ref}/reject", {"reason": "Again"}).json()["replayed"] is True
    # the people are free to apply again (B-5)
    assert Occupant.objects.filter(account=friend, released_at__isnull=True).count() == 0


def test_a_submitted_application_cannot_be_rejected_and_a_reason_never_promises_money():
    admin = signed_in(staff())
    row = make_application(external())
    refused(post(admin, f"{BASE}/{row.ref}/reject", {"reason": "No."}), 409, "VALIDATION_FAILED", "state")
    move(row, "PAID")
    for text in ("We will refund you", "your money back", "fee will be returned", "Reimbursement follows"):
        refused(post(admin, f"{BASE}/{row.ref}/reject", {"reason": text}), 400, "VALIDATION_FAILED", "reason")
    assert Application.objects.get(pk=row.pk).state == "PAID"


@pytest.mark.srs("FR-ACM-19", "AT-ACM-10b")
def test_at_acm_10b_the_rejection_email_text_has_no_money_back_wording():
    from apps.accommodation import wording
    from apps.notifications import templates

    spec = templates.REGISTRY["accommodation_rejected"]
    for text in (spec.subject, spec.body):
        assert wording.money_back_wording(text) is None
    for key in ("accommodation_confirmed", "accommodation_paid"):
        assert wording.money_back_wording(templates.REGISTRY[key].body) is None
    # an Admin edit that adds such wording is refused (ET-17); the negated forms the SRS needs are allowed
    from apps.notifications import rendering

    errors = rendering.validate(spec, spec.subject, spec.body + "\nYour fee will be returned to you.")
    assert "body" in errors
    assert not rendering.validate(spec, spec.subject, spec.body + "\nPayments are non-refundable.")


def test_the_rejection_email_renders_the_reason_and_nothing_personal():
    from apps.notifications import service

    admin = signed_in(staff())
    row = make_application(external(), state="PAID")
    post(admin, f"{BASE}/{row.ref}/reject", {"reason": "Eligibility was misstated."})
    email = EmailLog.objects.get(template="accommodation_rejected")
    assert service.deliver(email.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    body = mail.outbox[-1].body
    assert "Eligibility was misstated." in body and row.ref in body
    assert "TEST_G" not in body and "9123456780" not in body


def test_the_confirmation_email_lists_the_nights_the_amount_and_every_member():
    from apps.notifications import service

    admin = signed_in(staff())
    a, b = external(), external()
    a.full_name, b.full_name = "Ananya Rao", "Bhavna Iyer"
    a.save(update_fields=["full_name"])
    b.save(update_fields=["full_name"])
    row = make_application(a, (b,), state="PAID")
    post(admin, f"{BASE}/{row.ref}/confirm")
    for email in EmailLog.objects.filter(template="accommodation_confirmed"):
        assert service.deliver(email.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    body = mail.outbox[-1].body
    assert "10 Feb 2027 to 12 Feb 2027" in body and "3 nights" in body
    assert "Rs " not in body and "cash" in body and "warden" in body  # 4.13d: no amount; who is paid
    assert "Ananya Rao" in body and "Bhavna Iyer" in body and row.ref in body


def test_an_email_about_a_decision_that_no_longer_holds_is_not_sent():
    from apps.notifications import service

    admin = signed_in(staff())
    row = make_application(external(), state="PAID")
    post(admin, f"{BASE}/{row.ref}/confirm")
    post(admin, f"{BASE}/{row.ref}/reject", {"reason": "Changed our mind."})  # CONFIRMED -> REJECTED
    email = EmailLog.objects.get(template="accommodation_confirmed")
    assert service.deliver(email.pk, now=timezone.now() + timedelta(seconds=1)) == "FAILED"
    email.refresh_from_db()
    assert (email.state, email.last_error) == ("FAILED", "not-current")


@pytest.mark.srs("FR-ACM-9", "ED-33")
def test_the_welfare_endpoint_is_the_only_reader_it_is_audited_and_never_cached():
    admin = signed_in(staff())
    applicant, friend = external(), external()
    row = make_application(applicant, (friend,))
    OccupantWelfare.objects.filter(occupant__account=friend).update(
        medical_status="DECLARED", medical_description="Peanut allergy", contact_phone="9988776655"
    )
    detail = json.dumps(admin.get(f"{BASE}/{row.ref}").json())
    listing = json.dumps(admin.get(BASE).json())
    for text in (detail, listing):
        assert "Peanut" not in text and "9988776655" not in text and "welfare" not in text
    purpose = {"purpose": "ACCOMMODATION_OPERATIONS", "note": "Arrival check"}
    response = post(admin, f"{BASE}/{row.ref}/welfare", purpose)
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    people = response.json()["welfare"]
    assert [p["account_id"] for p in people] == [applicant.pk, friend.pk]
    assert people[1]["medical"] == {"status": "DECLARED", "description": "Peanut allergy"}
    assert people[1]["emergency_contact"]["phone"] == "9988776655"
    record = AuditLog.objects.get(action="accommodation.welfare_viewed")
    # review M-4: the audit row keeps ids and the purpose only; the note is stored apart, keyed by audit id
    assert record.target_id == row.ref and record.metadata == {
        "accounts": [applicant.pk, friend.pk],
        "purpose": "ACCOMMODATION_OPERATIONS",
    }
    assert WelfareAccessNote.objects.get(audit_id=record.audit_id).note == "Arrival check"
    assert "Peanut" not in json.dumps(record.metadata) and record.actor_id
    post(admin, f"{BASE}/{row.ref}/welfare", purpose)
    assert AuditLog.objects.filter(action="accommodation.welfare_viewed").count() == 2  # every read
    assert post(signed_in(external()), f"{BASE}/{row.ref}/welfare", purpose).status_code == 403
    assert post(admin, f"{BASE}/AC-00000000/welfare", purpose).status_code == 404


@pytest.mark.srs("FR-ACM-8", "FR-ACM-9", "ED-32")
def test_an_admin_corrects_a_recorded_gender_with_a_reason_and_it_is_audited_without_the_value():
    admin = signed_in(staff())
    person = external()
    record_gender(person, "TEST_G1")
    url = f"/api/admin/accommodation/participants/{person.pk}/gender"
    refused(post(admin, url, {"gender": "TEST_G2"}), 400, "VALIDATION_FAILED", "reason")
    refused(post(admin, url, {"gender": "NOT_OFFERED", "reason": "fix"}), 400, "VALIDATION_FAILED", "gender")
    assert post(admin, url, {"gender": "TEST_G2", "reason": "Entered wrongly at signup."}).status_code == 200
    row = ParticipantGender.objects.get(account=person)
    assert (row.gender_id, row.source) == ("TEST_G2", "ADMIN")
    record = AuditLog.objects.get(action="accommodation.gender_corrected")
    assert record.reason == "Entered wrongly at signup." and "TEST_G" not in json.dumps(record.metadata)
    make_application(person)
    refused(post(admin, url, {"gender": "TEST_G1", "reason": "again"}), 409, "VALIDATION_FAILED", "state")
    assert (
        post(
            admin, "/api/admin/accommodation/participants/999999/gender", {"gender": "TEST_G1", "reason": "x"}
        ).status_code
        == 404
    )


def test_the_admin_review_routes_refuse_every_other_role():
    row = make_application(external(), state="PAID")
    for api in (signed_in(external()), signed_in(staff("COIN_MANAGER"))):
        assert api.get(BASE).status_code == 403
        assert api.get(f"{BASE}/{row.ref}").status_code == 403
        assert post(api, f"{BASE}/{row.ref}/confirm").status_code == 403
        assert post(api, f"{BASE}/{row.ref}/reject", {"reason": "x"}).status_code == 403


PURPOSE = {"purpose": "EMERGENCY", "note": "Fire drill"}
LOOKUP = "/api/admin/accommodation/welfare/lookup"
DISCLOSURES = "/api/admin/accommodation/welfare/disclosures"


@pytest.mark.srs("ED-33", scope="infrastructure")
def test_every_welfare_read_is_a_post_that_states_its_purpose_and_keeps_the_reason_out_of_the_url():
    admin = signed_in(staff())
    row = make_application(external())
    uid = row.applicant.unique_user_id
    for url, base in ((f"{BASE}/{row.ref}/welfare", {}), (LOOKUP, {"uid": uid})):
        assert admin.get(url).status_code == 405  # a GET would put the reason and the uid in an access log
        for bad in ({}, {"purpose": "CURIOSITY"}, {"purpose": ""}, {"purpose": None}):
            response = post(admin, url, {**base, **bad})
            assert response.status_code == 400 and "purpose" in response.json()["errors"], (url, bad)
        assert "note" in post(admin, url, {**base, **PURPOSE, "note": "x" * 121}).json()["errors"]
        assert post(admin, url, {**base, **PURPOSE, "note": "a\x00b"}).status_code == 400
        assert post(admin, url, {**base, **PURPOSE, "extra": 1}).status_code == 400
    assert not AuditLog.objects.filter(
        action="accommodation.welfare_viewed"
    ).exists()  # a refusal reads nothing


@pytest.mark.srs("ED-33", scope="infrastructure")
def test_the_emergency_lookup_returns_one_persons_current_declaration_and_audits_the_purpose():
    admin = signed_in(staff())
    person, friend = external(), external()
    row = make_application(person, (friend,))
    OccupantWelfare.objects.filter(occupant__account=person).update(
        medical_status="DECLARED", medical_description="Epilepsy"
    )
    response = post(admin, LOOKUP, {"uid": person.unique_user_id, **PURPOSE})
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    (entry,) = response.json()["welfare"]
    assert entry["application_ref"] == row.ref and entry["account_id"] == person.pk  # only this person's
    assert entry["medical"] == {"status": "DECLARED", "description": "Epilepsy"}
    assert friend.unique_user_id not in response.content.decode()
    record = AuditLog.objects.get(action="accommodation.welfare_viewed")
    assert record.participant_id == person.pk and record.metadata["purpose"] == "EMERGENCY"
    assert "note" not in record.metadata and "Epilepsy" not in json.dumps(record.metadata)
    assert WelfareAccessNote.objects.get(audit_id=record.audit_id).note == "Fire drill"
    move(row, "EXPIRED")  # released: no longer a current declaration
    assert post(admin, LOOKUP, {"uid": person.unique_user_id, **PURPOSE}).json()["welfare"] == []
    assert post(admin, LOOKUP, {"uid": "TF26-ZZZZZZZZ", **PURPOSE}).status_code == 404
    assert post(admin, LOOKUP, {"uid": "a\x00b", **PURPOSE}).status_code == 400
    assert post(admin, LOOKUP, PURPOSE).status_code == 400  # exactly one person: no uid, no list
    many = post(admin, LOOKUP, {"uid": [person.unique_user_id, friend.unique_user_id], **PURPOSE})
    assert many.status_code == 400 and "uid" in many.json()["errors"]


def test_the_lookup_is_limited_per_admin_and_fails_closed(monkeypatch):
    from apps.accommodation import limits

    monkeypatch.setattr(limits, "LIMIT", 2)
    admin = signed_in(staff())
    other = signed_in(staff())
    person = external()
    body = {"uid": person.unique_user_id, **PURPOSE}
    assert post(admin, LOOKUP, body).status_code == 200 and post(admin, LOOKUP, body).status_code == 200
    limited = post(admin, LOOKUP, body)
    assert limited.status_code == 429 and "Retry-After" in limited
    assert post(other, LOOKUP, body).status_code == 200  # the limit is per Admin
    from apps.accounts.throttles import RateLimitStoreUnavailable

    def down(self, key, timeout):
        raise RateLimitStoreUnavailable

    monkeypatch.setattr(limits.LookupLimiter, "_increment", down)
    assert post(signed_in(staff()), LOOKUP, body).status_code == 503  # fails closed, never open


@pytest.mark.srs("ED-33", scope="infrastructure")
def test_a_disclosure_is_an_audit_only_note_with_no_sensitive_values():
    admin = signed_in(staff())
    person = external()
    body = {
        "subject_uid": person.unique_user_id,
        "purpose": "EMERGENCY",
        "disclosed_to": "Hostel Warden, Block B",
        "note": "Phoned the warden about a medical emergency",
    }
    created = post(admin, DISCLOSURES, body)
    assert created.status_code == 201 and created["Cache-Control"] == "no-store"
    record = AuditLog.objects.get(action="accommodation.welfare_disclosed")
    assert record.participant_id == person.pk and record.actor_id
    assert record.metadata == {"purpose": "EMERGENCY", "disclosed_to": "Hostel Warden, Block B"}
    assert (
        WelfareAccessNote.objects.get(audit_id=record.audit_id).note
        == "Phoned the warden about a medical emergency"
    )
    for bad, field in (
        ({**body, "purpose": "FUN"}, "purpose"),
        ({**body, "disclosed_to": ""}, "disclosed_to"),
        ({**body, "disclosed_to": "x" * 201}, "disclosed_to"),
        ({**body, "subject_uid": "Asha Verma"}, "subject_uid"),
        ({**body, "extra": 1}, "extra"),
    ):
        response = post(admin, DISCLOSURES, bad)
        assert response.status_code == 400 and field in response.json()["errors"], bad
    assert post(admin, DISCLOSURES, {**body, "subject_uid": "TF26-ZZZZZZZZ"}).status_code == 404
    assert AuditLog.objects.filter(action="accommodation.welfare_disclosed").count() == 1


def test_only_an_admin_reaches_the_welfare_lookup_and_the_disclosure_note():
    person = external()
    for api in (
        signed_in(external()),
        signed_in(staff("COIN_MANAGER")),
        signed_in(staff("EVENT_COORDINATOR")),
    ):
        assert post(api, LOOKUP, {"uid": person.unique_user_id, **PURPOSE}).status_code == 403
        assert (
            post(
                api,
                DISCLOSURES,
                {"subject_uid": person.unique_user_id, "purpose": "EMERGENCY", "disclosed_to": "x"},
            ).status_code
            == 403
        )
    assert not AuditLog.objects.filter(
        action__in=["accommodation.welfare_viewed", "accommodation.welfare_disclosed"]
    ).exists()


def test_h2_every_welfare_read_shares_one_per_admin_limit_and_fails_closed(monkeypatch):
    """Security review H-2: the per-application read and PR #4's per-record read use the same bucket as the
    emergency lookup (30 in 15 minutes per Admin), and a limiter store that is down refuses (503)."""
    from apps.accommodation import limits
    from tests.accommodation.world import make_application as make
    from tests.accommodation.world import post as send

    monkeypatch.setattr(limits, "LIMIT", 3)
    admin = signed_in(staff())
    row = make(external())
    person = row.applicant
    hostel = f"/api/admin/accommodation/requests/{_hostel_request().pk}/welfare"
    reads = (
        lambda: send(admin, f"{BASE}/{row.ref}/welfare", PURPOSE),
        lambda: send(admin, LOOKUP, {"uid": person.unique_user_id, **PURPOSE}),
        lambda: send(admin, hostel, PURPOSE),
    )
    assert [call().status_code for call in reads] == [200, 200, 200]  # three reads, one bucket
    for call in reads:
        limited = call()
        assert limited.status_code == 429 and "Retry-After" in limited
    from apps.accounts.throttles import RateLimitStoreUnavailable

    def down(self, key, timeout):
        raise RateLimitStoreUnavailable

    monkeypatch.setattr(limits.LookupLimiter, "_increment", down)
    other = signed_in(staff())
    assert send(other, f"{BASE}/{row.ref}/welfare", PURPOSE).status_code == 503
    assert send(other, hostel, PURPOSE).status_code == 503
    assert (
        AuditLog.objects.filter(action="accommodation.welfare_viewed").count() == 3
    )  # a refusal reads nothing


def _hostel_request():
    from apps.accommodation.models import HostelRequest
    from tests.accommodation.world import open_requests

    open_requests()
    person = account(sap="70011117777")
    from tests.accommodation.test_requests import body as request_body
    from tests.accommodation.test_requests import put as request_put

    assert request_put(signed_in(person), request_body()).status_code == 201
    return HostelRequest.objects.get(account=person)
