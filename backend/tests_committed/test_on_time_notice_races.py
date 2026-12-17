# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Owner decision 16 under concurrency, on two committing connections: a notice being stored while the expiry
job runs, and the job holding the payment while the notice arrives."""

from __future__ import annotations

import time
import uuid

import pytest
from django.db import transaction

from apps.payments import api, jobs, locking, processing, registry, webhook
from apps.payments.payables import PayableNotReady, PaymentBusy, Purpose
from tests.payments import stub
from tests_committed.race import Pause, _run, blocked_by, committed, pause_race
from tests_committed.test_payment_races import (  # noqa: F401
    _world,
    all_clean,
    callbacks,
    capture_body,
    deliver,
    new_payer,
    new_target,
    outcomes,
    start,
    state_of,
)

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-PAY-7", "FR-PAY-11", scope="infrastructure")]
DEADLINE_SECONDS = 2.0


def _open_payment():
    payer = new_payer()
    target = new_target(payer, deadline=DEADLINE_SECONDS)
    return start(payer, target)


def _wait_past_deadline(observer, payment) -> None:
    while not observer.execute(
        "SELECT statement_timestamp() > expires_at FROM payments_payment WHERE id = %s", [payment.pk]
    ).fetchone()[0]:
        time.sleep(0.05)


def test_the_job_skips_a_payment_while_its_in_time_notice_is_being_stored(monkeypatch, observer):
    payment = _open_payment()
    body = capture_body(payment)
    ran = {}

    def late_job():
        _wait_past_deadline(observer_two, payment)
        ran["report"] = jobs.expire_due()

    observer_two = observer

    def delivery():
        # Tx-P is refused once, so only Tx-R commits: the job's run is the one between receipt and processing
        with registry.override({stub.TARGET_TYPE: stub.StubPayable(not_ready=frozenset({"success"}))}):
            return deliver(body)()

    results = pause_race(
        monkeypatch,
        observer,
        delivery,
        late_job,
        owner=webhook,
        name="after_notice_stored",
        second_blocks=False,
    )
    assert results["first"] == ("ok", 503)
    assert (ran["report"].errors, state_of(observer, payment)) == (0, "PENDING")
    assert committed(jobs.expire_due).errors == 0 and state_of(observer, payment) == "PENDING"

    def reprocess():
        receipt = observer_receipt(observer, payment)
        try:
            return processing.process(receipt_id=receipt, source="WEBHOOK").outcome
        except PayableNotReady:
            return "not_ready"

    assert committed(reprocess) == "APPLIED"
    assert state_of(observer, payment) == "SUCCESS" and outcomes(observer, payment) == ["APPLIED"]
    assert callbacks(observer, payment, "success") == 1 and callbacks(observer, payment, "expired") == 0
    all_clean()


def observer_receipt(observer, payment) -> int:
    return observer.execute(
        "SELECT id FROM payments_webhookreceipt WHERE payment_id = %s", [payment.pk]
    ).fetchone()[0]


def test_a_notice_that_arrives_while_the_job_holds_the_payment_is_late_and_is_never_applied(
    monkeypatch, observer
):
    payment = _open_payment()
    body = capture_body(payment)
    _wait_past_deadline(observer, payment)
    pause = Pause()
    original = locking.lock_payment

    def paused(payment_id, *, skip_locked):
        row = original(payment_id, skip_locked=skip_locked)
        pause.stop()
        return row

    monkeypatch.setattr(locking, "lock_payment", paused)
    results = _run(
        pause,
        jobs.expire_due,
        deliver(body),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="lock_payment",
    )
    monkeypatch.setattr(locking, "lock_payment", original)
    assert results["second"] == ("ok", 200)
    assert state_of(observer, payment) == "EXPIRED" and outcomes(observer, payment) == ["LATE_CAPTURE"]
    assert callbacks(observer, payment, "success") == 0 and callbacks(observer, payment, "expired") == 1
    all_clean()


def test_a_deadline_close_that_holds_the_payment_when_an_in_time_notice_arrives_leaves_it_to_the_notice(
    monkeypatch, observer
):
    """The target's own expiry (`close_open` to EXPIRED) against a capture received before the deadline."""
    payer = new_payer()
    target = new_target(payer)
    payment = start(payer, target)
    body = capture_body(payment)
    pause = Pause()
    original = locking.lock_payment

    def paused(payment_id, *, skip_locked):
        row = original(payment_id, skip_locked=skip_locked)
        pause.stop()
        return row

    def close():
        with transaction.atomic():
            lock = registry.get(stub.TARGET_TYPE).acquire(
                target_id=target, purpose=Purpose.CLOSE, actor_id=None, skip_locked=True
            )
            try:
                api.close_open(
                    lock=lock,
                    to_state="EXPIRED",
                    reason="TARGET_EXPIRED",
                    actor_id=None,
                    correlation_id=uuid.uuid4(),
                    skip_locked=True,
                )
            except PaymentBusy:
                return "busy"
            return "closed"

    monkeypatch.setattr(locking, "lock_payment", paused)
    results = _run(
        pause, close, deliver(body), second_waits=lambda: blocked_by(observer, pause.pid), what="lock_payment"
    )
    monkeypatch.setattr(locking, "lock_payment", original)
    assert (results["first"], results["second"]) == (("ok", "busy"), ("ok", 200))
    assert state_of(observer, payment) == "SUCCESS" and outcomes(observer, payment) == ["APPLIED"]
    assert callbacks(observer, payment, "success") == 1 and callbacks(observer, payment, "expired") == 0
    all_clean()
