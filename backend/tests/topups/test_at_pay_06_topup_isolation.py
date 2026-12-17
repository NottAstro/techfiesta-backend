"""AT-PAY-06 (top-up half; FR-PAY-3; adoption section 2): a payment belongs to exactly one target of one
type, in both directions."""

from __future__ import annotations

import pytest

from apps.payments.models import Payment
from tests.ledger.helpers import sqlstate
from tests.payments.schema_helpers import insert_payment
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-PAY-06", "FR-PAY-3", scope="infrastructure")
def test_topup_isolation_a_topup_ref_sent_as_a_registration_order_and_an_order_ref_sent_as_a_topup_are_404():
    tw.open_topups(10)
    client = tw.signed_in()
    ref = tw.started(client, 10000)["id"]
    as_order = tw.post(
        client,
        tw.PAY,
        {"target_type": "REGISTRATION_ORDER", "target_id": ref},
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    assert as_order.status_code == 404
    as_topup = tw.post(
        client,
        tw.PAY,
        {"target_type": "TOPUP", "target_id": "OR-ABCD2345"},
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    assert as_topup.status_code == 404
    assert Payment.objects.count() == 0


@pytest.mark.srs("AT-PAY-06", "FR-PAY-3", scope="infrastructure")
def test_topup_isolation_a_cross_type_or_cross_topup_link_is_refused_and_the_target_is_immutable():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    first, second = (tw.topup(tw.started(client, 10000)["id"]) for _ in range(2))
    payment_id = insert_payment(
        account.pk, target_type="TOPUP", flow="TOPUP", target_id=first.pk, amount=10000
    )
    insert = "INSERT INTO topups_topuppayment (topup_id, payment_id, target_type) VALUES (%s, %s, %s)"
    assert sqlstate(insert, [second.pk, payment_id, "TOPUP"]) == "23503"
    assert sqlstate(insert, [first.pk, payment_id, "REGISTRATION_ORDER"]) in ("23503", "23514")
    # the payment's target is immutable (4.5's guard trigger), so a link can never be re-pointed
    assert (
        sqlstate("UPDATE payments_payment SET target_id = %s WHERE id = %s", [second.pk, payment_id])
        == "23001"
    )


@pytest.mark.srs("AT-PAY-06")
def test_a_captured_topup_payment_cannot_be_applied_to_a_registration():
    """A real top-up payment is captured while a registration order of the same participant awaits payment:
    it pays the top-up only, and the database refuses to move it to the order."""
    from apps.registrations.models import RegistrationOrder
    from tests.payments.helpers import deliver
    from tests.registrations.helpers import checkout, client_for, make_event

    tw.open_topups(10)
    api = tw.signed_in()
    ref = tw.started(api, 10000)["id"]
    started = tw.post(
        api, tw.PAY, {"target_type": "TOPUP", "target_id": ref}, HTTP_IDEMPOTENCY_KEY=tw.new_key()
    )
    assert started.status_code == 201, started.content
    payment = Payment.objects.get(ref=started.json()["payment"]["id"])
    buyer = payment.payer
    ordered = checkout(client_for(buyer), [make_event(fee=10000)], 10000)
    assert ordered.status_code == 201, ordered.content
    order = RegistrationOrder.objects.get(payer_id=buyer.pk)

    assert deliver(payment).status_code == 200

    payment.refresh_from_db()
    order.refresh_from_db()
    assert (payment.state, payment.flow) == ("SUCCESS", "TOPUP")
    assert order.state == "AWAITING_PAYMENT"
    refusal = sqlstate(
        "UPDATE payments_payment SET flow = 'REGISTRATION', target_type = 'REGISTRATION_ORDER', "
        "target_id = %s WHERE id = %s",
        [order.pk, payment.pk],
    )
    assert refusal == "23001"
