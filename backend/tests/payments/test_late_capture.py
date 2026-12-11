"""Review H-2 and owner decisions SD-120 (OQ-P2 (a)): a capture after the payment's deadline is
LATE_CAPTURE and
the payment stays terminal, whichever of the job and the webhook ran first; a second payment never starts
under
an existing SUCCESS; DUPLICATE_CAPTURE is classified before any update; SUCCESS is a terminal poll state."""

from __future__ import annotations

import pytest

from apps.payments import jobs, reconcile
from apps.payments.adapters import fake
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from tests.festival.fest_helpers import refused
from tests.payments import stub
from tests.payments.helpers import deliver, history, initiate, payer, receipts, refresh, signed_in, started

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def pending(probe):
    account = payer()
    target = stub.make_target(account.pk, expires_in_seconds=600)
    return account, target, started(signed_in(account), target)


@pytest.mark.srs("FR-PAY-11", "FR-PAY-8", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize("job_first", [True, False])
def test_a_late_capture_expires_the_payment_first_then_records_late_capture(pending, advance, job_first):
    account, target, payment = pending
    advance(3600)
    if job_first:
        jobs.expire_due()
    assert deliver(payment).status_code == 200
    payment = refresh(payment)
    assert (
        payment.state == "EXPIRED" and payment.gateway_payment_id is None and payment.applied_outcome is None
    )
    assert [r.outcome for r in receipts(payment)] == ["LATE_CAPTURE"]
    assert stub.callbacks("success") == [] and len(stub.callbacks("expired")) == 1
    assert history(payment) == ["INITIATED", "PENDING", "EXPIRED"]
    assert stub.target_state(target) == "EXPIRED"  # the target's own deadline passed: it expired too


@pytest.mark.srs("FR-PAY-11", "infrastructure", scope="infrastructure")
def test_a_late_capture_through_a_payable_that_cannot_expire_yet_waits(pending, advance):
    from apps.payments import registry

    account, target, payment = pending
    advance(3600)
    with registry.override({stub.TARGET_TYPE: stub.StubPayable(not_ready=frozenset({"expired"}))}):
        assert deliver(payment).status_code == 503
    assert (
        refresh(payment).state == "PENDING" and receipts(payment)[0].outcome == "RECEIVED"
    )  # nothing half done


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_a_late_capture_is_listed_by_reconciliation_as_gateway_only_never_applied(pending, advance):
    from datetime import timedelta

    from apps.payments import clock

    account, target, payment = pending
    gateway_payment = sim.capture(gateway_order_id=payment.gateway_order_id, force=True)
    advance(3600)
    jobs.expire_due()
    items = reconcile.compare(
        flow="ACCOMMODATION", since=clock.now() - timedelta(days=1), until=clock.now() + timedelta(days=1)
    )
    classes = {(i.klass, i.payment_ref) for i in items}
    assert ("GATEWAY_ONLY", payment.ref) in classes
    assert gateway_payment.gateway_payment_id and refresh(payment).state == "EXPIRED"


@pytest.mark.srs("FR-PAY-7", "FR-PAY-3e", "infrastructure", scope="infrastructure")
def test_a_payment_cannot_start_under_a_success_and_a_second_capture_is_a_duplicate_before_any_update(
    pending,
):
    account, target, payment = pending
    assert deliver(payment, payment_id="pay_one").status_code == 200
    assert refresh(payment).state == "SUCCESS"
    again = initiate(signed_in(account), target)
    assert (
        refused(again, 409, "ORDER_ALREADY_PAID") and Payment.objects.count() == 1
    )  # never a 23505, never a 500
    assert deliver(payment, payment_id="pay_two").status_code == 200
    payment = refresh(payment)
    assert payment.gateway_payment_id == "pay_one" and [r.outcome for r in receipts(payment)] == [
        "APPLIED",
        "DUPLICATE_CAPTURE",
    ]
    assert len(stub.callbacks("success")) == 1


@pytest.mark.srs("FR-PAY-5", "infrastructure", scope="infrastructure")
def test_success_is_a_terminal_poll_state_with_confirmed_true(pending):
    account, target, payment = pending
    deliver(payment)
    body = signed_in(account).get(f"/api/payments/{payment.ref}").json()
    assert body["payment"]["state"] == "SUCCESS" and body["payment"]["confirmed"] is True
    assert body["checkout"] is None  # the checkout block is only for PENDING


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_success_not_applied_is_reported_by_reconciliation(pending):
    from datetime import timedelta

    from apps.payments import clock, registry
    from apps.payments.payables import NotApplied

    account, target, payment = pending
    with registry.override({stub.TARGET_TYPE: stub.StubPayable(on_success_result=NotApplied("TARGET_GONE"))}):
        assert deliver(payment).status_code == 200
    payment = refresh(payment)
    assert (payment.state, payment.applied_outcome, payment.applied_reason) == (
        "SUCCESS",
        "NOT_APPLIED",
        "TARGET_GONE",
    )
    items = reconcile.compare(
        flow="ACCOMMODATION", since=clock.now() - timedelta(days=1), until=clock.now() + timedelta(days=1)
    )
    assert ("SUCCESS_NOT_APPLIED", payment.ref) in {(i.klass, i.payment_ref) for i in items}


@pytest.mark.srs("FR-PAY-7", "infrastructure", scope="infrastructure")
def test_a_capture_that_names_the_order_before_tx2_committed_records_the_order_then_succeeds(probe):
    """A capture matched by our receipt while the payment is still INITIATED: INITIATED to PENDING first."""
    account = payer()
    target = stub.make_target(account.pk)
    fake.FAILURES["create_order"] = 1
    assert initiate(signed_in(account), target).status_code == 503  # the order exists nowhere yet
    payment = Payment.objects.get()
    order = fake.FakeAdapter().create_order(
        receipt=payment.ref, amount_paise=payment.amount_paise, currency="INR", expires_at=payment.expires_at
    )
    body = sim.event_body(
        event="payment.captured",
        order_id=order.gateway_order_id,
        payment_id="pay_early",
        receipt=payment.ref,
        amount=payment.amount_paise,
    )
    from tests.payments.helpers import webhook

    assert webhook(body).status_code == 200
    payment = refresh(payment)
    assert payment.state == "SUCCESS" and payment.gateway_order_id == order.gateway_order_id
    assert history(payment) == ["INITIATED", "PENDING", "SUCCESS"]
