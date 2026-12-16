# ruff: noqa: E501
"""4.14b2: the order checks over orders made by 4.6b1's real PAID path, and the Admin apply route for a missed
registration webhook (AT-PAY-24, AT-PAY-26, AT-REG-22; FR-ANL-16a, FR-ANL-17)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.payments.adapters import fake_simulator as sim
from apps.reconciliation import checks
from apps.reconciliation.types import CheckStatus
from apps.registrations.models import Registration
from tests.festival.fest_helpers import make_account
from tests.payments.helpers import deliver
from tests.reconciliation.helpers import BASE, post, signed_in
from tests.registrations.helpers import make_event, planted
from tests.registrations.test_confirmation import order_of, rewards, start

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


def paid_order(shopper):
    _, client = shopper
    payment, ref = start(client, [make_event(fee=10000, base_coin_reward=25)], 10000)
    assert deliver(payment).status_code == 200
    return order_of(ref)


def rows() -> list[tuple[str, str]]:
    admin = signed_in(make_account(Role.ADMIN))
    return [(r["check"], r["order"]) for r in admin.get(f"{BASE}/orders").json()["results"]]


@pytest.mark.srs("AT-PAY-24", "FR-ANL-16a")
def test_a_paid_order_with_a_child_left_unmarked_is_an_order_discrepancy(shopper):
    order = paid_order(shopper)
    assert rows() == [] and checks.evaluate("O-1").status == CheckStatus.PASS
    # the child as it was before the confirmation: the order stays PAID, its registration was never marked
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'PENDING_PAYMENT', is_paid = false, "
                "paid_at = NULL, confirmed_at = NULL, base_coins_awarded = NULL, qr_token = NULL "
                "WHERE order_id = %s",
                [order.pk],
            )
        ]
    )
    assert ("CHILD_NOT_PAID", order.ref) in rows()
    result = checks.evaluate("O-1")
    assert result.status == CheckStatus.FAIL and f"ORDER:CHILD_NOT_PAID:{order.ref}" in result.refs


@pytest.mark.srs("AT-REG-22", "FR-ANL-16a")
def test_a_child_marked_paid_with_no_paid_parent_is_an_order_discrepancy(shopper):
    _, client = shopper
    _, ref = start(client, [make_event(fee=10000)], 10000)
    order = order_of(ref)
    planted([("UPDATE registrations_registration SET is_paid = true, paid_at = now() WHERE order_id = %s", [order.pk])])  # fmt: skip
    assert ("CHILD_PAID_NO_PAID_ORDER", ref) in rows()


@pytest.mark.srs("AT-PAY-26", "FR-ANL-17")
def test_the_admin_apply_route_advances_the_children_of_a_missed_webhook_through_the_normal_path(shopper):
    account, client = shopper
    payment, ref = start(client, [make_event(fee=10000, base_coin_reward=30)], 10000)
    sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id="pay_missed_route")
    admin = signed_in(make_account(Role.ADMIN))
    url = f"{BASE}/payments/{payment.ref}/apply"
    response = post(admin, url, {"reason": "The gateway shows the capture"})
    assert response.status_code == 200 and response.json()["outcome"] == "APPLIED", response.content
    order = order_of(ref)
    child = Registration.objects.get(order=order)
    assert order.state == "PAID" and child.state == "CONFIRMED" and child.is_paid
    assert [entry.amount for entry in rewards(account)] == [30]
    assert post(admin, url, {"reason": "Sent a second time"}).status_code in (200, 409)
    assert len(rewards(account)) == 1
