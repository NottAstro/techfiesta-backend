"""`POST /api/webhooks/payment` (plan section 6.2; FR-API-23, FR-PAY-5, FR-PAY-7, FR-PAY-8; reviews M-1,
M-3, M-6, H-3):
a verified delivery answers 200 whatever it decides; receipts classify captures and keep only what they
must."""

from __future__ import annotations

import pytest
from django.test import Client

from apps.audit.models import AuditLog
from apps.payments import registry
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment, WebhookReceipt
from tests.payments import stub
from tests.payments.helpers import (
    WEBHOOK,
    capture_event,
    deliver,
    history,
    payer,
    receipts,
    refresh,
    signed_in,
    started,
    webhook,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def pending(probe):
    account = payer()
    return started(signed_in(account), stub.make_target(account.pk))


@pytest.mark.srs("FR-PAY-9")
@pytest.mark.srs("FR-API-23", "FR-PAY-5")
def test_a_verified_capture_confirms_once_stores_the_payload_and_needs_no_csrf_or_session(pending):
    response = Client(enforce_csrf_checks=True).generic(
        "POST", WEBHOOK, body := capture_event(pending), "application/json", headers=sim.signed_headers(body)
    )
    assert response.status_code == 200 and response.json() == {"ok": True}
    payment = refresh(pending)
    assert payment.state == "SUCCESS" and payment.applied_outcome == "APPLIED"
    assert payment.gateway_payment_id and payment.gateway_signature.startswith("t=")  # FR-PAY-9
    [receipt] = receipts(payment)
    assert (
        receipt.outcome == "APPLIED"
        and bytes(receipt.raw_body) == body
        and payment.decided_by_receipt_id == receipt.pk
    )
    assert stub.callbacks("success") == [("success", payment.ref)]


@pytest.mark.srs("FR-API-23", "infrastructure", scope="infrastructure")
def test_the_webhook_ignores_a_session_cookie_and_other_methods_are_refused(pending):
    owner = signed_in(pending.payer)  # a participant's browser cookie rides along: it changes nothing
    assert webhook(capture_event(pending), client=owner).status_code == 200
    assert Client().get(WEBHOOK).status_code == 405
    assert Client().put(WEBHOOK, b"{}", "application/json").status_code == 405


@pytest.mark.srs("FR-API-23", "FR-PAY-8", "infrastructure", scope="infrastructure")
def test_an_unmatched_event_answers_200_keeps_only_a_hash_and_changes_nothing(pending):
    body = sim.event_body(
        event="payment.captured",
        order_id="order_nobody",
        payment_id="pay_x1",
        receipt="PY-00000000",
        amount=5,
    )
    assert webhook(body).status_code == 200
    receipt = WebhookReceipt.objects.get(outcome="UNMATCHED")
    assert receipt.raw_body is None and receipt.body_sha256 and receipt.payment_id is None
    assert refresh(pending).state == "PENDING"


@pytest.mark.srs("FR-PAY-7", "FR-API-23", "infrastructure", scope="infrastructure")
def test_an_event_of_no_interest_is_ignored_keeping_only_a_hash(pending):
    body = sim.event_body(
        event="subscription.charged", order_id=pending.gateway_order_id, receipt=pending.ref
    )
    assert webhook(body).status_code == 200
    [receipt] = receipts(pending)
    assert receipt.outcome == "IGNORED" and receipt.raw_body is None
    assert refresh(pending).state == "PENDING"


@pytest.mark.srs("FR-PAY-8", "infrastructure", scope="infrastructure")
def test_a_failed_attempt_is_not_terminal_and_a_later_capture_still_confirms(pending):
    attempt = sim.event_body(
        event="payment.attempt_failed",
        order_id=pending.gateway_order_id,
        payment_id="pay_try1",
        receipt=pending.ref,
        amount=pending.amount_paise,
    )
    assert webhook(attempt).status_code == 200
    assert refresh(pending).state == "PENDING" and receipts(pending)[0].outcome == "ATTEMPT_FAILED"
    assert deliver(pending).status_code == 200
    assert refresh(pending).state == "SUCCESS"


@pytest.mark.srs("FR-PAY-8", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    ("event", "state", "reason"),
    [("order.failed", "FAILED", "GATEWAY_FAILED"), ("payment.cancelled", "CANCELLED", "GATEWAY_CANCELLED")],
)
def test_an_order_failure_or_cancellation_ends_the_payment_and_runs_on_failure_once(
    pending, event, state, reason
):
    body = sim.event_body(event=event, order_id=pending.gateway_order_id, receipt=pending.ref)
    assert webhook(body).status_code == 200 and webhook(body).status_code == 200  # a retry changes nothing
    payment = refresh(pending)
    assert (payment.state, payment.terminal_reason) == (state, reason)
    assert stub.callbacks("failure") == [("failure", payment.ref)] and stub.callbacks("success") == []
    assert history(payment) == ["INITIATED", "PENDING", state]


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_an_amount_or_currency_mismatch_is_never_applied(pending):
    assert deliver(pending, amount=pending.amount_paise - 1).status_code == 200
    assert refresh(pending).state == "PENDING" and receipts(pending)[0].outcome == "AMOUNT_MISMATCH"
    assert stub.callbacks() == []


@pytest.mark.srs("FR-PAY-7", "FR-PAY-10", "infrastructure", scope="infrastructure")
def test_a_second_gateway_payment_is_a_duplicate_capture_and_a_second_event_for_one_capture_a_duplicate(
    pending,
):
    assert deliver(pending, payment_id="pay_first").status_code == 200
    assert deliver(pending, payment_id="pay_first").status_code == 200  # another event id, the same capture
    assert deliver(pending, payment_id="pay_second").status_code == 200
    assert [r.outcome for r in receipts(refresh(pending))] == ["APPLIED", "DUPLICATE", "DUPLICATE_CAPTURE"]
    assert len(stub.callbacks("success")) == 1


@pytest.mark.srs("FR-PAY-10", "FR-DATA-4", "infrastructure", scope="infrastructure")
def test_a_gateway_payment_already_used_by_another_payment_is_a_duplicate_capture(probe):
    a, b = payer(), payer()
    first = started(signed_in(a), stub.make_target(a.pk))
    second = started(signed_in(b), stub.make_target(b.pk))
    assert deliver(first, payment_id="pay_shared").status_code == 200
    assert deliver(second, payment_id="pay_shared").status_code == 200
    assert refresh(second).state == "PENDING" and receipts(second)[0].outcome == "DUPLICATE_CAPTURE"


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_an_order_that_is_not_the_recorded_one_is_listed_never_applied(pending):
    assert deliver(pending, order_id="order_somebody_elses").status_code == 200  # matched by our receipt
    assert refresh(pending).state == "PENDING" and receipts(pending)[0].outcome == "ORDER_MISMATCH"
    assert stub.callbacks() == []


@pytest.mark.srs("FR-PAY-8", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    ("event", "outcome"), [("payment.refunded", "REFUNDED"), ("payment.disputed", "DISPUTED")]
)
def test_refunds_and_disputes_are_listed_and_change_no_state(pending, event, outcome):
    body = sim.event_body(
        event=event,
        order_id=pending.gateway_order_id,
        payment_id="pay_r",
        receipt=pending.ref,
        amount=pending.amount_paise,
    )
    assert webhook(body).status_code == 200
    assert refresh(pending).state == "PENDING" and receipts(pending)[0].outcome == outcome


@pytest.mark.srs("FR-PAY-7", "infrastructure", scope="infrastructure")
def test_the_event_key_comes_from_the_signed_bytes_and_a_replay_adds_no_audit_row(pending):
    body = capture_event(pending, event_id="evt_fixed1")
    assert webhook(body, headers={**sim.signed_headers(body), "X-Event-Id": "evt_forged"}).status_code == 200
    assert [r.event_key for r in receipts(pending)] == ["evt:evt_fixed1"]
    before = AuditLog.objects.filter(action__startswith="payments.").count()
    assert webhook(body).status_code == 200
    assert AuditLog.objects.filter(action__startswith="payments.").count() == before  # no audit on a conflict


@pytest.mark.srs("FR-PAY-7", "infrastructure", scope="infrastructure")
def test_an_event_with_an_invalid_field_is_other_keyed_by_the_hash_of_its_bytes(pending):
    body = sim.event_body(
        event="payment.captured",
        order_id=pending.gateway_order_id,
        payment_id="pay_ok",
        receipt=pending.ref,
        amount=True,
    )
    assert webhook(body).status_code == 200
    receipt = WebhookReceipt.objects.get()  # it names no usable ids, so it matches no payment
    assert (
        receipt.event_kind == "OTHER"
        and receipt.event_key.startswith("sha256:")
        and receipt.outcome == "UNMATCHED"
    )
    assert receipt.raw_body is None and refresh(pending).state == "PENDING"
    nul = sim.event_body(
        event="payment.captured", order_id="order_x\u0000", payment_id="pay_ok", receipt=pending.ref, amount=5
    )
    assert webhook(nul).status_code == 200  # a NUL becomes an OTHER event, never a 500


@pytest.mark.srs("FR-PAY-7", "infrastructure", scope="infrastructure")
def test_a_payable_that_is_not_ready_answers_503_and_the_receipt_waits(pending):
    handler = stub.StubPayable(not_ready=frozenset({"success"}))
    with registry.override({stub.TARGET_TYPE: handler}):
        response = deliver(pending)
        assert response.status_code == 503 and response["Retry-After"] == "2"
    assert refresh(pending).state == "PENDING" and receipts(pending)[0].outcome == "RECEIVED"
    assert deliver(pending).status_code == 200  # the gateway's retry, once the payable is ready
    assert refresh(pending).state == "SUCCESS"


def test_a_payment_on_a_target_with_no_registered_payable_waits_too(pending):
    with registry.override({}):
        assert deliver(pending).status_code == 503
    assert Payment.objects.get(pk=pending.pk).state == "PENDING"
