# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The cash record under concurrency (4.13e; ED-C51), on real worker connections that commit. Run as its own
session:
`pytest tests_committed`.

Each race pauses `first` while it holds the application row lock (`locks.lock_application`) and checks what
`second` does. Every race uses new people (cash records are append-only and can never be deleted)."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from apps.accommodation import cash, locks
from apps.accounts.models import Account
from tests_committed.race import active_admin, committed, pause_race
from tests_committed.test_accommodation_races import clean, make_people, open_with_capacity_for, submit_as

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-ACM-12", "FR-ACM-19a", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _booking_closed_afterwards(observer):
    yield
    observer.execute(
        "UPDATE accommodation_settings SET version = version + 1, intake_mode = 'CLOSED', "
        "review_required = false WHERE id = 1"
    )


def confirmed_application() -> tuple[str, int]:
    """A real submission (no review, so CONFIRMED with its emails) by a new external person."""
    (owner,) = make_people(1)
    open_with_capacity_for(2)
    return committed(submit_as(owner)), active_admin()


def collect(ref: str, admin_pk: int, amount: int):
    return lambda: (
        cash.record(
            actor=Account.objects.get(pk=admin_pk),
            application_ref=ref,
            position=1,
            kind=cash.COLLECTION,
            amount_paise=amount,
            status=cash.COLLECTED,
            collection_date=date.today(),
            warden_name="Mr Warden",
            responsible_name="",
            reason="",
            corrects_ref=None,
            correlation_id=uuid.uuid4(),
        ).ref
    )


def refund(ref: str, admin_pk: int, amount: int):
    return lambda: (
        cash.record(
            actor=Account.objects.get(pk=admin_pk),
            application_ref=ref,
            position=1,
            kind=cash.REFUND,
            amount_paise=amount,
            status=cash.RECORDED,
            collection_date=date.today(),
            warden_name="Mr Warden",
            responsible_name="Mr Warden",
            reason="Left a day early",
            corrects_ref=None,
            correlation_id=uuid.uuid4(),
        ).ref
    )


def cancel(entry_ref: str, admin_pk: int):
    return lambda: (
        cash.cancel(
            actor=Account.objects.get(pk=admin_pk),
            ref=entry_ref,
            reason="Entered in error",
            correlation_id=uuid.uuid4(),
        ).ref
    )


def count(observer, ref: str, kind: str) -> int:
    sql = (
        "SELECT count(*) FROM accommodation_cashentry e "
        "JOIN accommodation_application a ON a.id = e.application_id "
        "WHERE a.ref = %s AND e.kind = %s"
    )
    return observer.execute(sql, [ref, kind]).fetchone()[0]


def test_two_admins_recording_the_same_collection_at_once_make_exactly_one_record(monkeypatch, observer):
    ref, admin_pk = confirmed_application()
    results = pause_race(
        monkeypatch,
        observer,
        collect(ref, admin_pk, 150_000),
        collect(ref, active_admin(), 150_000),
        owner=locks,
        name="lock_application",
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409), results
    assert count(observer, ref, "COLLECTION") == 1
    clean()


def test_a_refund_waiting_on_the_cancellation_of_its_collection_is_refused(monkeypatch, observer):
    """The collection is cancelled while a refund of it is being recorded: the refund, serialised after,
    finds no
    cash held and is refused, so the cash the warden holds never goes below zero."""
    ref, admin_pk = confirmed_application()
    entry = committed(collect(ref, admin_pk, 150_000))
    results = pause_race(
        monkeypatch,
        observer,
        cancel(entry, admin_pk),
        refund(ref, active_admin(), 100_000),
        owner=locks,
        name="lock_application",
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409), results
    assert count(observer, ref, "REFUND") == 0
    clean()


def test_a_cancellation_waiting_on_a_refund_of_the_collection_is_refused(monkeypatch, observer):
    ref, admin_pk = confirmed_application()
    entry = committed(collect(ref, admin_pk, 150_000))
    results = pause_race(
        monkeypatch,
        observer,
        refund(ref, admin_pk, 100_000),
        cancel(entry, active_admin()),
        owner=locks,
        name="lock_application",
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409), results
    assert count(observer, ref, "REFUND") == 1
    clean()
