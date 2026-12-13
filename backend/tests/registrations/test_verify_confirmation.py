# ruff: noqa: E501  (long lines in test data and SQL text)
"""`registrations_verify` additions of slice 4.6b1 (plan 4.6b section 5.8, CF-18; AT-PAY-24, AT-REG-22, AT-PAY-25
at infrastructure scope; FR-ANL-16a): each check against a planted row (owner role, user triggers disabled inside the
test's own transaction, the 4.6a1 pattern), and a confirmed world is clean."""

from __future__ import annotations

import pytest

from apps.accounts.models import AccountState
from apps.registrations import verify
from apps.registrations.models import RegistrationOrder
from tests.payments.helpers import capture_event, deliver, webhook
from tests.registrations.helpers import checkout, make_event, planted
from tests.registrations.test_confirmation import order_of, start

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


def paid_world(shopper, *, fee=10000, reward=25):
    account, client = shopper
    event = make_event(fee=fee, base_coin_reward=reward)
    payment, ref = start(client, [event], fee)
    assert deliver(payment).status_code == 200
    return account, client, order_of(ref), event, payment


def found(text: str) -> bool:
    return any(text in problem for problem in verify.problems())


@pytest.mark.srs("FR-ANL-16a", "AT-PAY-24", scope="infrastructure")
def test_a_confirmed_failed_and_zero_total_world_is_clean(shopper):
    account, client, order, event, payment = paid_world(shopper)
    free = make_event(fee=0, base_coin_reward=5)
    assert checkout(client, [free], 0, key="zero-verify-1").status_code == 201
    other = make_event(fee=3000)
    p2, r2 = start(client, [other], 3000)
    assert webhook(capture_event(p2, event="order.failed")).status_code == 200
    assert verify.problems() == []


@pytest.mark.srs("FR-ANL-16a", "AT-PAY-24", scope="infrastructure")
def test_paid_with_an_unconverted_reservation_or_an_unpaid_child_is_found(shopper):
    _, _, order, _, _ = paid_world(shopper)
    planted(
        [
            (
                "UPDATE registrations_capacityreservation SET resolved_at = resolved_at - interval '1 second' WHERE order_id = %s",
                [order.pk],
            )
        ]
    )
    assert found("PAID but a reservation is not CONVERTED at paid_at")


@pytest.mark.srs("FR-ANL-16a", "AT-PAY-24", scope="infrastructure")
def test_a_paid_order_without_its_success_payment_for_the_total_is_found(shopper):
    _, _, order, _, payment = paid_world(shopper)
    assert not found("exactly one SUCCESS payment")  # the clean case: the amount matches
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET total_amount = total_amount + 1 WHERE id = %s",
                [order.pk],
            )
        ]
    )
    assert found("exactly one SUCCESS payment for the total")
    assert payment.pk


@pytest.mark.srs("FR-ANL-16a", "AT-REG-22", scope="infrastructure")
def test_a_child_marked_paid_on_an_unpaid_order_is_found(shopper):
    account, client = shopper
    event = make_event(fee=10000)
    start(client, [event], 10000)
    order = RegistrationOrder.objects.get(payer=account)
    planted(
        [
            (
                "UPDATE registrations_registration SET is_paid = true, paid_at = now() WHERE order_id = %s",
                [order.pk],
            )
        ]
    )
    assert found("marked paid on an order that is not PAID")


@pytest.mark.srs("FR-ANL-16a", "AT-PAY-25", scope="infrastructure")
def test_a_missing_reward_entry_or_one_for_an_unconfirmed_child_is_found(shopper):
    _, _, order, _, _ = paid_world(shopper, reward=25)
    planted(
        [("UPDATE registrations_registration SET base_coins_awarded = 26 WHERE order_id = %s", [order.pk])]
    )
    assert found("reward entry is missing, repeated or different")


@pytest.mark.srs("FR-ANL-16a", scope="infrastructure")
def test_a_counter_that_disagrees_with_the_converted_places_is_found(shopper):
    from apps.events.models import RegisterableEvent

    _, _, _, event, _ = paid_world(shopper)
    RegisterableEvent.objects.filter(pk=event.pk).update(places_taken=0)
    assert any(event.ref in p and "places_taken 0 differs" in p for p in verify.problems())
    RegisterableEvent.objects.filter(pk=event.pk).update(places_taken=1)


@pytest.mark.srs("FR-ANL-16a", "AT-PAY-25", scope="infrastructure")
def test_a_failed_order_with_a_live_child_is_found_and_held_registrations_are_listed(shopper):
    account, client, order, _, _ = paid_world(shopper)
    other = make_event(fee=3000)
    p2, r2 = start(client, [other], 3000)
    failed = order_of(r2)
    assert webhook(capture_event(p2, event="order.failed")).status_code == 200
    planted(
        [
            (
                "UPDATE registrations_registration SET void_reason = 'ORDER_EXPIRED' WHERE order_id = %s",
                [failed.pk],
            )
        ]
    )
    assert found("FAILED but a reservation is not RELEASED ORDER_FAILED")
    planted(
        [
            (
                "UPDATE registrations_registration SET void_reason = 'ORDER_FAILED' WHERE order_id = %s",
                [failed.pk],
            )
        ]
    )
    type(account).objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', held_reason = 'ACCOUNT_NOT_ACTIVE', confirmed_at = NULL, base_coins_awarded = NULL, qr_token = NULL WHERE order_id = %s",
                [order.pk],
            )
        ]
    )
    assert any("paid but held" in n for n in verify.notices())


@pytest.mark.srs("FR-ANL-16a", scope="infrastructure")
def test_a_held_registration_of_a_reinstated_payer_is_still_listed_with_the_account_state(shopper):
    """Review M-1: no account-state filter; the message shows the state now."""
    account, client, order, _, _ = paid_world(shopper)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', held_reason = 'ACCOUNT_NOT_ACTIVE', confirmed_at = NULL, "
                "base_coins_awarded = NULL, qr_token = NULL WHERE order_id = %s",
                [order.pk],
            )
        ]
    )
    assert account.state == AccountState.ACTIVE  # reinstated (never suspended here): the row must still show
    assert any("paid but held (the account is ACTIVE)" in n for n in verify.notices())
