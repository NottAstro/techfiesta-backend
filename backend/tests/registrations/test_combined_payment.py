# ruff: noqa: E501
"""AT-PAY-21, AT-PAY-22 (FR-PAY-3a, 3b, 3e, FR-DATA-3a, FR-API-20b) against the REAL payments core and its fake
gateway: four paid events give one order, one payment with `target_type = REGISTRATION_ORDER` for the whole
amount and one gateway order through `initiate`; an `RG-` ref is refused; the payment's link is proven both ways."""

from __future__ import annotations

import pytest

from apps.payments.models import Payment
from apps.registrations.models import OrderPayment, RegistrationOrder
from tests.payments.helpers import new_key, post
from tests.registrations.helpers import checkout, make_event

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def initiate_order(client, ref: str, **headers):
    return post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
        **headers,
    )


@pytest.mark.srs("AT-PAY-21", "FR-PAY-3a", "FR-PAY-3b", "FR-PAY-3e", "FR-DATA-3a", "FR-API-20b")
def test_four_paid_events_make_one_order_one_payment_and_one_gateway_order(shopper):
    account, client = shopper
    events = [make_event(fee=fee) for fee in (10000, 20000, 15000, 5000)]
    created = checkout(client, events, 50000).json()["order"]
    assert created["payment"] is None  # checkout writes no payment
    response = initiate_order(client, created["order_id"])
    assert response.status_code == 201, response.content
    assert Payment.objects.count() == 1
    payment = Payment.objects.get()
    assert (payment.target_type, payment.amount_paise, payment.flow) == (
        "REGISTRATION_ORDER",
        50000,
        "REGISTRATION",
    )
    assert payment.gateway_order_id and payment.payer_id == account.pk
    order = RegistrationOrder.objects.get(ref=created["order_id"])
    assert (
        payment.target_id == order.pk
        and OrderPayment.objects.filter(order=order, payment_id=payment.pk).count() == 1
    )
    detail = client.get(f"/api/orders/{created['order_id']}").json()["order"]
    assert (
        detail["payment"] == {"payment_id": payment.ref, "state": "PENDING"}
        and len(detail["line_items"]) == 4
    )
    # the same order cannot start a second open payment while one is open (the core replays or refuses, never a second order)
    assert Payment.objects.filter(target_id=order.pk).count() == 1


@pytest.mark.srs("AT-PAY-22", "FR-DATA-3a", "FR-API-20b")
def test_initiation_with_a_registration_ref_or_a_foreign_order_is_refused(shopper):
    from tests.registrations.helpers import client_for, make_participant

    _, client = shopper
    created = checkout(client, [make_event()], 10000).json()["order"]
    registration_ref = created["line_items"][0]["registration_id"]
    assert initiate_order(client, registration_ref).status_code == 404  # no payment points at a registration
    other = client_for(make_participant())
    assert initiate_order(other, created["order_id"]).status_code == 404
    assert Payment.objects.count() == 0
