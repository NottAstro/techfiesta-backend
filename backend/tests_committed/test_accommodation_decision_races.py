# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""An Admin's accommodation decision against another decision and against the hold sweep, on real worker
connections that commit (FR-ACM-15, 18). Run as its own session: `pytest tests_committed`.

Since the owner decision of 17 December 2026 accommodation takes no online payment: an application has no
amount and no hold, and awaits the Admin while SUBMITTED. The races here earlier paid an application first,
which the API no longer allows. Each race pauses `first` while it holds the application row lock and checks
what `second` does.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from apps.accommodation import clock, expiry, locks, review
from apps.accounts.models import Account
from tests_committed.race import active_admin, committed, pause_race
from tests_committed.test_accommodation_races import (
    clean,
    make_people,
    open_with_capacity_for,
    submit_as,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-ACM-15", "FR-ACM-18", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _booking_closed_afterwards(observer):
    yield
    observer.execute(
        "UPDATE accommodation_settings SET version = version + 1, intake_mode = 'CLOSED', "
        "review_required = false WHERE id = 1"
    )


def applied_for(observer) -> tuple[str, int]:
    """(application ref, an Admin id)."""
    (owner,) = make_people(1)
    open_with_capacity_for(2)
    observer.execute(
        "UPDATE accommodation_settings SET version = version + 1, review_required = true WHERE id = 1"
    )
    return committed(submit_as(owner)), active_admin()


def confirm(ref: str, admin_pk: int):
    return lambda: (
        review.confirm(actor=Account.objects.get(pk=admin_pk), ref=ref, correlation_id=uuid.uuid4()).replayed
    )


def reject(ref: str, admin_pk: int):
    return lambda: (
        review.reject(
            actor=Account.objects.get(pk=admin_pk),
            ref=ref,
            reason="The uploaded ID is not valid.",
            correlation_id=uuid.uuid4(),
        ).replayed
    )


def state(observer, ref: str) -> str:
    sql = "SELECT state FROM accommodation_application WHERE ref = %s"
    return observer.execute(sql, [ref]).fetchone()[0]


def _lapse(monkeypatch) -> None:
    real = clock.instant
    monkeypatch.setattr(clock, "instant", lambda: real() + timedelta(days=2))


def test_two_confirmations_at_once_decide_once_and_the_second_is_a_replay(monkeypatch, observer):
    ref, admin_pk = applied_for(observer)
    results = pause_race(
        monkeypatch,
        observer,
        confirm(ref, admin_pk),
        confirm(ref, active_admin()),
        owner=locks,
        name="lock_application",
    )
    assert results["first"] == ("ok", False) and results["second"] == ("ok", True), results
    assert state(observer, ref) == "CONFIRMED"
    clean()


def test_a_rejection_waiting_on_a_confirmation_then_rejects_the_confirmed_application(monkeypatch, observer):
    ref, admin_pk = applied_for(observer)
    results = pause_race(
        monkeypatch,
        observer,
        confirm(ref, admin_pk),
        reject(ref, admin_pk),
        owner=locks,
        name="lock_application",
    )
    assert results["first"] == ("ok", False) and results["second"] == ("ok", False), results
    assert state(observer, ref) == "REJECTED"
    clean()


def test_a_confirmation_waiting_on_a_rejection_is_refused(monkeypatch, observer):
    ref, admin_pk = applied_for(observer)
    results = pause_race(
        monkeypatch,
        observer,
        reject(ref, admin_pk),
        confirm(ref, admin_pk),
        owner=locks,
        name="lock_application",
    )
    assert results["first"] == ("ok", False) and results["second"][:2] == ("refused", 409), results
    assert state(observer, ref) == "REJECTED"
    clean()


def test_the_hold_sweep_never_expires_an_application_that_has_no_hold(monkeypatch, observer):
    ref, admin_pk = applied_for(observer)
    _lapse(monkeypatch)
    committed(expiry.expire_due)
    assert state(observer, ref) == "SUBMITTED"
    assert committed(confirm(ref, admin_pk)) is False
    assert state(observer, ref) == "CONFIRMED"
    clean()
