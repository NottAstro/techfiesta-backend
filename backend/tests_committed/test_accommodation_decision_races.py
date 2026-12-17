# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""An Admin's accommodation decision against the payment capture and against the hold expiry, on real worker
connections that commit (FR-ACM-15, 18, 19; FR-PAY-5, 11). Run as its own session: `pytest tests_committed`.

Each race pauses `first` while it holds the application row lock and checks what `second` does. The real
application is submitted, paid through the real initiation and the fake gateway's signed webhook, decided by
`review.confirm` / `review.reject`, and expired by the hold sweep. Every race uses NEW participants.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from apps.accommodation import clock, expiry, locks, review
from apps.accommodation.models import Application, Settings
from apps.accounts.models import Account
from apps.payments import clock as payments_clock
from apps.payments import initiation, jobs
from apps.payments import verify as payments_verify
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from tests_committed.race import active_admin, committed, pause_race
from tests_committed.test_accommodation_races import (
    clean,
    make_people,
    open_with_capacity_for,
    submit_as,
)
from tests_committed.test_payment_races import capture_body, deliver

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-ACM-15", "FR-ACM-18", "FR-ACM-19", "FR-PAY-11", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _gateway_and_intake(observer):
    sim.reset()
    yield
    sim.reset()
    observer.execute(
        "UPDATE accommodation_settings SET version = version + 1, intake_mode = 'CLOSED', capacity = NULL, "
        "review_required = false WHERE id = 1"
    )


def applied_for(observer) -> tuple[str, int, Payment, int]:
    """(application ref, its id, its PENDING payment, an Admin id), with review required so that a captured
    application waits for the Admin in PAID."""
    (owner,) = make_people(1)
    open_with_capacity_for(2)
    observer.execute(
        "UPDATE accommodation_settings SET version = version + 1, review_required = true WHERE id = 1"
    )
    assert committed(lambda: Settings.objects.get(pk=1).review_required) is True
    # application ids far above the payment races' probe target ids (they count payments by target id alone)
    observer.execute(
        "SELECT setval(pg_get_serial_sequence('accommodation_application', 'id'), 900000 + %s)",
        [int(uuid.uuid4().int % 90000)],
    )
    ref = committed(submit_as(owner))

    def pay() -> int:
        return initiation.initiate(
            payer=Account.objects.get(pk=owner),
            target_type="ACCOMMODATION_APPLICATION",
            target_ref=ref,
            key=f"key-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        ).payment.pk

    payment_pk = committed(pay)
    pk = committed(lambda: Application.objects.get(ref=ref).pk)
    return ref, pk, committed(lambda: Payment.objects.get(pk=payment_pk)), active_admin()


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


def state(observer, pk: int) -> str:
    return observer.execute("SELECT state FROM accommodation_application WHERE id = %s", [pk]).fetchone()[0]


def payment_row(observer, payment: Payment) -> str:
    return observer.execute("SELECT state FROM payments_payment WHERE id = %s", [payment.pk]).fetchone()[0]


def all_clean() -> None:
    clean()
    assert committed(payments_verify.problems) == []


@pytest.mark.parametrize(("decision", "final"), [("confirm", "CONFIRMED"), ("reject", "REJECTED")])
def test_a_decision_arriving_during_the_capture_waits_and_then_decides_the_paid_application(
    monkeypatch, observer, decision, final
):
    ref, pk, payment, admin_pk = applied_for(observer)
    act = {"confirm": confirm, "reject": reject}[decision]
    results = pause_race(
        monkeypatch,
        observer,
        deliver(capture_body(payment)),
        act(ref, admin_pk),
        owner=locks,
        name="lock_application",
    )
    assert results["first"] == ("ok", 200) and results["second"] == ("ok", False), results
    assert state(observer, pk) == final
    assert payment_row(observer, payment) == "SUCCESS"  # a rejection writes nothing in payments (FR-ACM-18)
    all_clean()


@pytest.mark.parametrize("decision", ["confirm", "reject"])
def test_a_decision_made_before_the_capture_commits_is_refused_and_the_capture_still_applies(
    monkeypatch, observer, decision
):
    ref, pk, payment, admin_pk = applied_for(observer)
    act = {"confirm": confirm, "reject": reject}[decision]
    results = pause_race(
        monkeypatch,
        observer,
        act(ref, admin_pk),
        deliver(capture_body(payment)),
        owner=locks,
        name="lock_application",
    )
    assert results["first"][:2] == ("refused", 409), results
    assert results["second"] == ("ok", 200), results
    assert state(observer, pk) == "PAID" and payment_row(observer, payment) == "SUCCESS"
    all_clean()


def _lapse(monkeypatch) -> None:
    real, real_payments = clock.instant, payments_clock.now
    monkeypatch.setattr(clock, "instant", lambda: real() + timedelta(hours=2))
    monkeypatch.setattr(payments_clock, "now", lambda: real_payments() + timedelta(hours=2))


@pytest.mark.parametrize("decision", ["confirm", "reject"])
def test_a_decision_arriving_while_the_hold_expires_waits_and_is_refused(monkeypatch, observer, decision):
    ref, pk, payment, admin_pk = applied_for(observer)
    act = {"confirm": confirm, "reject": reject}[decision]
    _lapse(monkeypatch)
    results = pause_race(
        monkeypatch, observer, expiry.expire_due, act(ref, admin_pk), owner=locks, name="lock_application"
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409), results
    assert state(observer, pk) == "EXPIRED" and payment_row(observer, payment) == "EXPIRED"
    all_clean()


def test_the_expiry_sweep_skips_an_application_an_admin_is_deciding_and_takes_it_next_time(
    monkeypatch, observer
):
    ref, pk, payment, admin_pk = applied_for(observer)
    _lapse(monkeypatch)
    results = pause_race(
        monkeypatch,
        observer,
        reject(ref, admin_pk),
        expiry.expire_due,
        owner=locks,
        name="lock_application",
        second_blocks=False,
    )
    assert results["first"][:2] == ("refused", 409) and results["second"][0] == "ok", results
    assert state(observer, pk) == "SUBMITTED"  # skipped while the Admin held the row
    committed(expiry.expire_due)
    assert state(observer, pk) == "EXPIRED" and payment_row(observer, payment) == "EXPIRED"
    committed(jobs.expire_due)
    all_clean()
