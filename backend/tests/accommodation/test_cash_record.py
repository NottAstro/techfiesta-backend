"""4.13e: the cash record of the hostel warden's money (owner decisions ED-C49 and ED-C51, 18 December 2026).

An Admin records, on the warden's behalf, the amount the warden confirmed for an external participant; a
university participant is 0 rupees and has no record. Records are never edited or deleted: a wrong one is
cancelled with a reason and a corrected one is made. A cash refund is recorded with its amount, date, reason
and the person who paid it, and never exceeds the cash recorded as collected."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.accommodation.models import CashEntry, CashEvent
from apps.accounts.models import Role
from apps.audit.models import AuditLog
from tests.access.helpers import signed_in
from tests.accommodation.world import external, make_application, nmims, post, sqlstate, staff

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
ROOT = "/api/admin/accommodation"
TODAY = timezone.localdate().isoformat()


def body(**overrides) -> dict:
    values = {
        "occupant": 1,
        "kind": "COLLECTION",
        "amount_paise": 150_000,
        "status": "COLLECTED",
        "collection_date": TODAY,
        "warden_name": "Mr Warden",
        "warden_confirmed": True,
    }
    values.update(overrides)
    return values


def refund_body(**overrides) -> dict:
    values = body(kind="REFUND", amount_paise=50_000, responsible_name="Mr Warden", reason="Left a day early")
    values.pop("status")
    values.update(overrides)
    return values


@pytest.fixture
def world():
    person = external()
    application = make_application(person, free=True, state="CONFIRMED")
    admin = signed_in(staff())
    return person, application, admin


def record(admin, application, **overrides):
    return post(admin, f"{ROOT}/applications/{application.ref}/cash", body(**overrides))


def refund(admin, application, **overrides):
    return post(admin, f"{ROOT}/applications/{application.ref}/cash", refund_body(**overrides))


def entry_of(response) -> CashEntry:
    assert response.status_code == 201, response.content
    return CashEntry.objects.get(ref=response.json()["ref"])


def test_an_admin_records_what_the_warden_confirmed_with_the_date_and_who_recorded_it(world):
    person, application, admin = world
    entry = entry_of(record(admin, application))
    assert (entry.account_id, entry.kind, entry.amount_paise, entry.status) == (
        person.pk,
        "COLLECTION",
        150_000,
        "COLLECTED",
    )
    assert entry.collection_date.isoformat() == TODAY and entry.warden_name == "Mr Warden"
    assert entry.recorded_by.role == Role.ADMIN
    audit = AuditLog.objects.get(action="accommodation.cash_recorded", target_id=entry.ref)
    assert audit.actor_id == entry.recorded_by_id and audit.metadata["amount_paise"] == 150_000


def test_the_amount_is_only_recorded_never_calculated_or_suggested(world):
    _, application, admin = world
    config = admin.client.get(f"{ROOT}/applications/{application.ref}/cash").json()
    person = config["people"][0]
    assert person["charge_paise"] is None and person["category"] == "External" and person["held_paise"] == 0
    assert (
        record(admin, application, amount_paise=0).status_code == 400
    )  # a warden-confirmed amount is required


def test_a_university_participant_is_zero_rupees_and_cannot_be_given_a_cash_record():
    applicant = nmims()
    application = make_application(applicant, free=True, state="CONFIRMED")
    admin = signed_in(staff())
    refused = record(admin, application)
    assert refused.status_code == 409 and not CashEntry.objects.exists()
    shown = admin.client.get(f"{ROOT}/applications/{application.ref}/cash").json()["people"][0]
    assert shown["category"] == "University campus" and shown["charge_paise"] == 0
    assert refund(admin, application).status_code == 409


@pytest.mark.parametrize(
    "overrides",
    [
        {"warden_confirmed": False},
        {"warden_name": ""},
        {"collection_date": "TOMORROW"},
        {"status": "COLLECTED", "collection_date": None},
        {"amount_paise": 10**9},
        {"kind": "OTHER"},
        {"status": "CANCELLED"},
        {"reason": "not for a collection"},
    ],
)
def test_a_record_with_a_missing_or_wrong_field_is_refused_and_nothing_is_written(world, overrides):
    _, application, admin = world
    if overrides.get("collection_date") == "TOMORROW":  # resolved at run time, so a run across midnight stays valid
        overrides = {**overrides, "collection_date": (timezone.localdate() + timedelta(days=1)).isoformat()}
    assert record(admin, application, **overrides).status_code in (400, 409)
    assert not CashEntry.objects.exists()


def test_an_unknown_field_is_refused(world):
    _, application, admin = world
    assert record(admin, application, surprise=1).status_code == 400


def test_a_promised_amount_is_collected_later_once_only_and_never_after_a_cancellation(world):
    _, application, admin = world
    entry = entry_of(record(admin, application, status="NOT_COLLECTED", collection_date=None))
    assert entry.status == "NOT_COLLECTED" and entry.collection_date is None
    url = f"{ROOT}/cash/{entry.ref}/collected"
    assert (
        post(admin, url, {"collection_date": TODAY}).status_code == 400
    )  # the warden's receipt is confirmed
    assert post(admin, url, {"collection_date": TODAY, "warden_confirmed": True}).status_code == 200
    assert post(admin, url, {"collection_date": TODAY, "warden_confirmed": True}).status_code == 409
    event = CashEvent.objects.get(entry=entry)
    assert event.event == "COLLECTED" and event.collection_date.isoformat() == TODAY
    assert AuditLog.objects.filter(action="accommodation.cash_collected", target_id=entry.ref).count() == 1


def test_a_wrong_entry_is_cancelled_with_a_reason_and_a_corrected_entry_follows(world):
    _, application, admin = world
    wrong = entry_of(record(admin, application, amount_paise=500_000))
    cancel_url = f"{ROOT}/cash/{wrong.ref}/cancel"
    assert post(admin, cancel_url, {}).status_code == 400  # a reason is mandatory
    assert post(admin, cancel_url, {"reason": "ab"}).status_code == 400
    assert record(admin, application, amount_paise=50_000).status_code == 409  # one live record per person
    assert post(admin, cancel_url, {"reason": "Typed the wrong amount"}).status_code == 200
    assert post(admin, cancel_url, {"reason": "Typed the wrong amount"}).status_code == 409
    right = entry_of(record(admin, application, amount_paise=50_000, corrects=wrong.ref))
    assert right.corrects_id == wrong.pk
    assert record(admin, application, corrects=wrong.ref).status_code == 409  # corrected once
    cancelled = AuditLog.objects.get(action="accommodation.cash_cancelled", target_id=wrong.ref)
    assert cancelled.reason == "Typed the wrong amount"
    listing = admin.client.get(f"{ROOT}/cash?status=CANCELLED").json()
    assert [row["ref"] for row in listing["results"]] == [wrong.ref]
    assert listing["results"][0]["cancelled"]["reason"] == "Typed the wrong amount"


def test_only_a_cancelled_record_of_the_same_person_and_kind_can_be_corrected(world):
    person, application, admin = world
    live = entry_of(record(admin, application))
    other = make_application(external(), free=True, state="CONFIRMED")
    assert record(admin, application, corrects=live.ref).status_code == 400  # not cancelled
    post(admin, f"{ROOT}/cash/{live.ref}/cancel", {"reason": "Entered in error"})
    assert record(admin, other, corrects=live.ref).status_code == 400  # a different application
    assert record(admin, application, corrects="CS-00000000").status_code == 400


def test_a_cash_refund_records_amount_date_reason_and_the_person_who_paid_it(world):
    person, application, admin = world
    entry_of(record(admin, application, amount_paise=150_000))
    paid = entry_of(refund(admin, application))
    assert (paid.kind, paid.amount_paise, paid.status, paid.responsible_name, paid.reason) == (
        "REFUND",
        50_000,
        "RECORDED",
        "Mr Warden",
        "Left a day early",
    )
    audit = AuditLog.objects.get(action="accommodation.cash_refunded", target_id=paid.ref)
    assert audit.reason == "Left a day early" and audit.metadata["amount_paise"] == 50_000
    assert (
        admin.client.get(f"{ROOT}/applications/{application.ref}/cash").json()["people"][0]["held_paise"]
        == 100_000
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"reason": ""},
        {"reason": "no"},
        {"responsible_name": ""},
        {"collection_date": None},
        {"amount_paise": 150_001},
    ],
)
def test_a_refund_without_a_reason_person_or_date_or_above_the_cash_collected_is_refused(world, overrides):
    _, application, admin = world
    entry_of(record(admin, application, amount_paise=150_000))
    assert refund(admin, application, **overrides).status_code in (400, 409)
    assert CashEntry.objects.filter(kind="REFUND").count() == 0


def test_a_refund_cannot_be_recorded_before_any_cash_was_collected_or_after_it_was_cancelled(world):
    _, application, admin = world
    assert refund(admin, application).status_code == 409
    promised = entry_of(record(admin, application, status="NOT_COLLECTED", collection_date=None))
    assert refund(admin, application).status_code == 409  # promised cash is not held yet
    post(admin, f"{ROOT}/cash/{promised.ref}/cancel", {"reason": "The warden changed the amount"})
    assert refund(admin, application).status_code == 409


def test_a_collection_with_a_refund_against_it_cannot_be_cancelled_until_the_refund_is(world):
    _, application, admin = world
    collection = entry_of(record(admin, application, amount_paise=150_000))
    paid = entry_of(refund(admin, application, amount_paise=100_000))
    assert (
        post(admin, f"{ROOT}/cash/{collection.ref}/cancel", {"reason": "Entered in error"}).status_code == 409
    )
    assert (
        post(admin, f"{ROOT}/cash/{paid.ref}/cancel", {"reason": "Refund entered in error"}).status_code
        == 200
    )
    assert (
        post(admin, f"{ROOT}/cash/{collection.ref}/cancel", {"reason": "Entered in error"}).status_code == 200
    )


def test_a_record_is_never_updated_or_deleted_by_the_database_itself(world):
    _, application, admin = world
    entry = entry_of(record(admin, application))
    post(admin, f"{ROOT}/cash/{entry.ref}/cancel", {"reason": "Entered in error"})
    event = CashEvent.objects.get(entry=entry)

    def run(statement: str, *params):
        def call():
            with connection.cursor() as cursor:
                cursor.execute(statement, params)

        return call

    refused = "23001"  # restrict_violation, from accommodation_refuse_change()
    assert (
        sqlstate(run("UPDATE accommodation_cashentry SET amount_paise = 1 WHERE id = %s", entry.pk))
        == refused
    )
    assert sqlstate(run("DELETE FROM accommodation_cashentry WHERE id = %s", entry.pk)) == refused
    assert sqlstate(run("UPDATE accommodation_cashevent SET reason = 'x' WHERE id = %s", event.pk)) == refused
    assert sqlstate(run("DELETE FROM accommodation_cashevent WHERE id = %s", event.pk)) == refused
    with connection.cursor() as cursor:  # a TRUNCATE inside this transaction meets pending events first
        cursor.execute(
            "SELECT tgname FROM pg_trigger WHERE tgname LIKE 'accommodation_cash%%' AND NOT tgisinternal"
        )
        assert {name for (name,) in cursor.fetchall()} == {
            "accommodation_cashentry_append_only",
            "accommodation_cashentry_no_truncate",
            "accommodation_cashevent_append_only",
            "accommodation_cashevent_no_truncate",
        }
    entry.refresh_from_db()
    assert entry.amount_paise == 150_000


def test_only_an_admin_reads_or_writes_cash_records(world):
    _, application, admin = world
    entry = entry_of(record(admin, application))
    for who in (staff(Role.COIN_MANAGER), staff(Role.EVENT_COORDINATOR), external()):
        api = signed_in(who)
        assert api.client.get(f"{ROOT}/cash").status_code == 403
        assert api.client.get(f"{ROOT}/applications/{application.ref}/cash").status_code == 403
        assert post(api, f"{ROOT}/applications/{application.ref}/cash", body()).status_code == 403
        assert post(api, f"{ROOT}/cash/{entry.ref}/cancel", {"reason": "Entered in error"}).status_code == 403
        assert (
            post(
                api,
                f"{ROOT}/cash/{entry.ref}/collected",
                {"collection_date": TODAY, "warden_confirmed": True},
            ).status_code
            == 403
        )
    from django.test import Client

    assert Client().get(f"{ROOT}/cash").status_code in (401, 403)


def test_the_list_filters_by_status_and_kind_and_pages(world):
    _, application, admin = world
    entry_of(record(admin, application))
    entry_of(refund(admin, application))
    other = make_application(external(), free=True, state="CONFIRMED")
    entry_of(record(admin, other, status="NOT_COLLECTED", collection_date=None))
    listing = lambda query: admin.client.get(f"{ROOT}/cash?{query}").json()  # noqa: E731
    assert len(listing("")["results"]) == 3
    assert [r["kind"] for r in listing("kind=REFUND")["results"]] == ["REFUND"]
    assert len(listing("status=NOT_COLLECTED")["results"]) == 1
    assert len(listing("status=COLLECTED")["results"]) == 1
    assert len(listing("status=RECORDED")["results"]) == 1
    assert admin.client.get(f"{ROOT}/cash?status=bad").status_code == 400
    assert len(listing("page_size=2")["results"]) == 2


def test_no_collection_is_recorded_for_a_rejected_application(world):
    person, application, admin = world
    entry_of(record(admin, application))
    rejected = make_application(external(), free=True, state="REJECTED")
    assert record(admin, rejected).status_code == 409


def test_accommodation_verify_is_clean_after_normal_use_and_names_a_record_it_should_not_hold(world):
    from apps.accommodation import verify

    person, application, admin = world
    collection = entry_of(record(admin, application, amount_paise=150_000))
    entry_of(refund(admin, application, amount_paise=50_000))
    assert verify._cash_problems() == []
    uni = nmims()
    uni_application = make_application(uni, free=True, state="CONFIRMED")
    CashEntry.objects.create(
        ref="CS-ZZZZZZZZ",
        application=uni_application,
        account=uni,
        kind="COLLECTION",
        amount_paise=100,
        status="COLLECTED",
        collection_date=timezone.localdate(),
        warden_name="Mr Warden",
        recorded_by=collection.recorded_by,
        correlation_id=collection.correlation_id,
    )
    assert any("university participant" in problem for problem in verify._cash_problems())
