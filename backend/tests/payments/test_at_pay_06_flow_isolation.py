"""AT-PAY-06 / FR-PAY-3, 3e, FR-DATA-3a (infrastructure scope: AT-PAY-06 names top-ups and registrations,
which
arrive with 4.11a and 4.6a): a payment belongs to one flow, and dispatch reaches only the payment's own
payable."""

from __future__ import annotations

import pytest

from apps.payments import registry
from apps.payments.models import Payment
from tests.payments import stub
from tests.payments.helpers import deliver, new_key, payer, post, signed_in, started

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


class Spy:
    """A payable for another flow: it must never be called for a payment of this one."""

    def __init__(self, target_type: str) -> None:
        self.target_type = target_type
        self.calls: list[str] = []

    def __getattr__(self, name):
        def record(**kwargs):
            self.calls.append(name)
            return None

        return record


@pytest.mark.srs("AT-PAY-06", "FR-PAY-3", "infrastructure", scope="infrastructure")
def test_a_top_up_reference_sent_as_a_registration_order_is_refused_and_flows_stay_isolated(probe):
    account = payer()
    target = stub.make_target(account.pk)
    topup, registration = Spy("TOPUP"), Spy("REGISTRATION_ORDER")
    with registry.override({stub.TARGET_TYPE: probe, "TOPUP": topup, "REGISTRATION_ORDER": registration}):
        client = signed_in(account)
        # the stub's reference offered under another flow's target type: that flow's payable does not know it
        for other in ("TOPUP", "REGISTRATION_ORDER"):
            response = post(
                client,
                "/api/payments/initiate",
                {"target_type": other, "target_id": f"TP-{target}"},
                HTTP_IDEMPOTENCY_KEY=new_key(),
            )
            assert response.status_code == 404
        assert Payment.objects.count() == 0
        payment = started(client, target)
        assert payment.flow == "ACCOMMODATION"
        assert deliver(payment).status_code == 200
    # each handler saw only what its own flow sent: `resolve` for the wrong flow, nothing at all for the
    # payment
    assert topup.calls == ["resolve"] and registration.calls == ["resolve"]
    assert stub.callbacks("success")  # and the payment's own payable confirmed it


@pytest.mark.srs("FR-PAY-3e", "infrastructure", scope="infrastructure")
def test_there_is_no_registration_target_type_and_no_payable_can_register_one(probe):
    from django.core.exceptions import ImproperlyConfigured

    from apps.payments.types import TargetType

    assert {t.value for t in TargetType} == {"REGISTRATION_ORDER", "TOPUP", "ACCOMMODATION_APPLICATION"}
    with pytest.raises(ImproperlyConfigured):
        registry.register(Spy("REGISTRATION"))
    with pytest.raises(ImproperlyConfigured):
        registry.register(probe)  # a second payable for one type


@pytest.mark.srs("FR-PAY-3", "infrastructure", scope="infrastructure")
def test_a_payment_keeps_one_target_forever(probe):
    from django.db import connection

    from tests.ledger.helpers import sqlstate

    account = payer()
    payment = started(signed_in(account), stub.make_target(account.pk))
    other = stub.make_target(account.pk)
    assert (
        sqlstate("UPDATE payments_payment SET target_id = %s WHERE id = %s", [other, payment.pk]) == "23001"
    )
    assert (
        sqlstate(
            "UPDATE payments_payment SET flow = 'TOPUP', target_type = 'TOPUP' WHERE id = %s", [payment.pk]
        )
        == "23001"
    )
    assert connection.in_atomic_block
