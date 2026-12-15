"""Read-only `payments.api` helpers added for 4.11a2 (X-4): `receipt_outcome_counts` and
`target_ids_with_outcome`."""

from __future__ import annotations

import uuid

import pytest

from apps.payments import api, jobs, registry
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment, PaymentHistory, WebhookReceipt
from apps.payments.types import ReceiptOutcome, TargetType
from tests.payments import helpers as ph
from tests.payments import stub

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-TOP-15", scope="infrastructure")
def test_receipt_outcome_counts_returns_counts_only_and_writes_nothing(probe, advance):
    payer = ph.payer()
    client = ph.signed_in(payer)
    t1 = stub.make_target(payer.pk)
    t2 = stub.make_target(payer.pk, expires_in_seconds=600)
    p1 = ph.started(client, t1)
    p2 = ph.started(client, t2)
    assert ph.deliver(p1).status_code == 200
    for kind in ("payment.refunded", "payment.disputed"):
        body = sim.event_body(
            event=kind,
            order_id=p1.gateway_order_id,
            payment_id=p1.gateway_payment_id,
            receipt=p1.ref,
            amount=p1.amount_paise,
            currency=p1.currency,
        )
        assert ph.webhook(body).status_code == 200
    body2 = sim.event_body(
        event="payment.disputed",
        order_id=p1.gateway_order_id,
        payment_id=p1.gateway_payment_id,
        receipt=p1.ref,
        amount=p1.amount_paise,
        currency=p1.currency,
        event_id="evt_" + uuid.uuid4().hex[:12],
    )
    assert ph.webhook(body2).status_code == 200
    advance(3600)
    jobs.expire_due()
    assert ph.deliver(p2).status_code == 200

    before = (Payment.objects.count(), PaymentHistory.objects.count(), WebhookReceipt.objects.count())
    counts = api.receipt_outcome_counts(payment_ids=[p1.pk, p2.pk])
    assert (Payment.objects.count(), PaymentHistory.objects.count(), WebhookReceipt.objects.count()) == before
    assert counts == {
        p1.pk: {"APPLIED": 1, "REFUNDED": 1, "DISPUTED": 2},
        p2.pk: {"LATE_CAPTURE": 1},
    }
    assert api.receipt_outcome_counts(payment_ids=[]) == {}


@pytest.mark.srs("FR-TOP-15", scope="infrastructure")
def test_target_ids_with_outcome_filters_by_target_type_and_outcome_and_writes_nothing(probe):
    payer = ph.payer()
    client = ph.signed_in(payer)
    t1 = stub.make_target(payer.pk)
    t2 = stub.make_target(payer.pk)
    p1 = ph.started(client, t1)
    p2 = ph.started(client, t2)
    assert ph.deliver(p1).status_code == 200
    assert (
        ph.webhook(
            sim.event_body(
                event="payment.refunded",
                order_id=p1.gateway_order_id,
                payment_id=p1.gateway_payment_id,
                receipt=p1.ref,
                amount=p1.amount_paise,
                currency=p1.currency,
            )
        ).status_code
        == 200
    )
    with registry.override(
        {stub.TARGET_TYPE: stub.StubPayable(on_success_result=stub.NotApplied("NOT_ALLOWED_NOW"))}
    ):
        assert ph.deliver(p2).status_code == 200

    before = (Payment.objects.count(), WebhookReceipt.objects.count())
    assert api.target_ids_with_outcome(
        target_type=TargetType.ACCOMMODATION_APPLICATION, outcome=ReceiptOutcome.REFUNDED
    ) == frozenset({t1})
    assert (
        api.target_ids_with_outcome(target_type=TargetType.TOPUP, outcome=ReceiptOutcome.REFUNDED)
        == frozenset()
    )
    assert api.target_ids_with_outcome(
        target_type=TargetType.ACCOMMODATION_APPLICATION, outcome="SUCCESS_NOT_APPLIED"
    ) == frozenset({t2})
    assert (Payment.objects.count(), WebhookReceipt.objects.count()) == before
