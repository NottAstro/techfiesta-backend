"""Owner decision 16 (17 December 2026): a payment whose signature-verified success notice was RECEIVED on or
before the payment deadline is on time, even if it is processed later. Webhook receipts only; a capture that
really arrives late is still LATE_CAPTURE (SD-120 OQ-P2 (a))."""

from __future__ import annotations

import pytest
from django.db import transaction

from apps.payments import api, jobs, processing, registry
from apps.payments.payables import PayableNotReady, PaymentBusy, Purpose
from tests.payments import stub
from tests.payments.helpers import deliver, history, payer, receipts, refresh, signed_in, started, webhook

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.srs("FR-PAY-11", "FR-PAY-7", scope="infrastructure"),
]


@pytest.fixture
def pending(probe):
    account = payer()
    target = stub.make_target(account.pk, expires_in_seconds=600)
    return account, target, started(signed_in(account), target)


def received_but_unprocessed(payment, **kwargs):
    """The notice arrives and is stored; Tx-P cannot run yet (503), so the receipt stays RECEIVED."""
    with registry.override({stub.TARGET_TYPE: stub.StubPayable(not_ready=frozenset({"success"}))}):
        assert deliver(payment, **kwargs).status_code == 503


def test_a_notice_received_in_time_and_processed_late_succeeds_and_the_expiry_job_waits(pending, advance):
    account, target, payment = pending
    received_but_unprocessed(payment)
    advance(3600)
    report = jobs.expire_due()
    assert (report.done, report.skipped) == (0, 1) and refresh(payment).state == "PENDING"
    assert jobs.reprocess_received().done == 1
    payment = refresh(payment)
    assert (payment.state, payment.applied_outcome) == ("SUCCESS", "APPLIED")
    assert [r.outcome for r in receipts(payment)] == ["APPLIED"]
    assert len(stub.callbacks("success")) == 1 and stub.callbacks("expired") == []
    assert history(payment) == ["INITIATED", "PENDING", "SUCCESS"]
    assert jobs.expire_due().done == 0 and jobs.reprocess_received().done == 0


def test_a_gateway_retry_after_the_deadline_keeps_the_first_received_time(pending, advance):
    account, target, payment = pending
    received_but_unprocessed(payment, event_id="evt_same", payment_id="pay_same")
    advance(3600)
    assert deliver(payment, event_id="evt_same", payment_id="pay_same").status_code == 200
    assert refresh(payment).state == "SUCCESS" and len(receipts(payment)) == 1


def test_a_second_event_for_the_same_capture_after_the_deadline_applies_it_once(pending, advance):
    account, target, payment = pending
    received_but_unprocessed(payment, payment_id="pay_same")
    advance(3600)
    assert deliver(payment, payment_id="pay_same").status_code == 200  # another event id, same capture
    assert refresh(payment).state == "SUCCESS"
    jobs.reprocess_received()
    assert [r.outcome for r in receipts(refresh(payment))] == ["DUPLICATE", "APPLIED"]
    assert len(stub.callbacks("success")) == 1


def test_a_late_second_capture_does_not_expire_a_payment_whose_on_time_notice_waits(pending, advance):
    account, target, payment = pending
    received_but_unprocessed(payment, payment_id="pay_first")
    advance(3600)
    assert deliver(payment, payment_id="pay_second").status_code == 200
    assert refresh(payment).state == "PENDING" and stub.callbacks("expired") == []
    jobs.reprocess_received()
    payment = refresh(payment)
    assert (payment.state, payment.gateway_payment_id) == ("SUCCESS", "pay_first")
    assert [r.outcome for r in receipts(payment)] == ["APPLIED", "LATE_CAPTURE"]


def test_a_failure_event_after_the_deadline_does_not_expire_over_a_waiting_on_time_notice(pending, advance):
    from apps.payments.adapters import fake_simulator as sim

    account, target, payment = pending
    received_but_unprocessed(payment)
    advance(3600)
    body = sim.event_body(
        event="order.failed",
        order_id=payment.gateway_order_id,
        payment_id=None,
        receipt=payment.ref,
        amount=payment.amount_paise,
    )
    assert webhook(body).status_code == 200
    assert refresh(payment).state == "PENDING" and stub.callbacks("expired") == []


def test_a_targets_own_expiry_cannot_close_a_payment_with_a_waiting_on_time_notice(pending, advance, probe):
    account, target, payment = pending
    received_but_unprocessed(payment)
    advance(3600)
    with transaction.atomic():
        lock = probe.acquire(target_id=target, purpose=Purpose.CLOSE, actor_id=None, skip_locked=True)
        with pytest.raises(PaymentBusy):
            api.close_open(
                lock=lock,
                to_state="EXPIRED",
                reason="TARGET_EXPIRED",
                actor_id=None,
                correlation_id=payment.correlation_id,
                skip_locked=True,
            )
    assert refresh(payment).state == "PENDING"


def test_a_notice_with_the_wrong_amount_does_not_hold_the_payment_open(pending, advance, monkeypatch):
    account, target, payment = pending

    def busy(**kwargs):
        raise PayableNotReady("busy")

    with monkeypatch.context() as patch:  # a mismatch is classified before any callback: stop Tx-P itself
        patch.setattr(processing, "process", busy)
        assert deliver(payment, amount=payment.amount_paise - 1).status_code == 503
    advance(3600)
    assert jobs.reprocess_received().done == 1
    assert [r.outcome for r in receipts(payment)] == ["AMOUNT_MISMATCH"]
    assert jobs.expire_due().done == 1 and refresh(payment).state == "EXPIRED"
