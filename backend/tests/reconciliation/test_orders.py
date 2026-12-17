# ruff: noqa: E501
"""The order-level checks (FR-ANL-16a; T-4; AT-PAY-23, AT-PAY-25): each of the six SRS rows on a seeded order."""

from __future__ import annotations

import uuid

import pytest
from django.db.models import Sum

from apps.accounts.models import Role
from apps.reconciliation import orders
from apps.registrations import expiry
from apps.registrations.models import OrderLineItem, RegistrationOrder
from tests.ledger.helpers import make_staff
from tests.payments.helpers import deliver, signed_in
from tests.payments.payable_contract import started_ref
from tests.reconciliation.helpers import scalar
from tests.registrations.helpers import planted

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def paid_order(world, amount: int = 60000):
    """An order paid through the real payable and a verified capture: PAID, CONVERTED, CONFIRMED."""
    client = signed_in(world.payer())
    order_id, ref = world.target(amount_paise=amount)
    payment = started_ref(client, world, ref)
    assert deliver(payment).status_code == 200
    assert RegistrationOrder.objects.get(pk=order_id).state == "PAID"
    return order_id, ref, payment


def found(check: str | None = None) -> set[tuple[str, str]]:
    return {(f.check, f.order) for f in orders.findings(check=check)}


def test_a_clean_paid_order_has_no_finding(world):
    paid_order(world)
    assert orders.findings() == []


@pytest.mark.srs("AT-PAY-23")
@pytest.mark.srs("FR-ANL-16a", scope="infrastructure")
def test_row_1_an_order_total_that_differs_from_its_line_items(world):
    order_id, ref, _ = paid_order(world)
    lines = OrderLineItem.objects.filter(order_id=order_id).aggregate(total=Sum("fee_amount"))["total"]
    assert RegistrationOrder.objects.get(pk=order_id).total_amount == lines  # equal, and nothing reported
    assert orders.findings() == []
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET total_amount = total_amount - 1 WHERE id = %s",
                [order_id],
            )
        ]
    )
    assert ("TOTAL_MISMATCH", ref) in found()
    [finding] = [f for f in orders.findings() if f.check == "TOTAL_MISMATCH"]
    assert (
        finding.subject_key == f"ORDER:TOTAL_MISMATCH:{ref}"
        and finding.total_paise == 59999
        and finding.state == "PAID"
    )
    # surfaced to the Admin by the reconciliation route (the Admin's session, real URL)
    shown = signed_in(make_staff(Role.ADMIN)).get(
        "/api/admin/reconciliation/orders", {"check": "TOTAL_MISMATCH"}
    )
    assert shown.status_code == 200, shown.content
    assert ref in shown.content.decode()


@pytest.mark.srs("AT-PAY-24")
@pytest.mark.srs("FR-ANL-16a", scope="infrastructure")
def test_row_2_an_order_paid_with_a_child_never_marked_paid(world):
    order_id, ref, _ = paid_order(world)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'PENDING_PAYMENT', is_paid = false, paid_at = NULL, confirmed_at = NULL, base_coins_awarded = NULL, qr_token = NULL WHERE order_id = %s",
                [order_id],
            )
        ]
    )
    assert ("CHILD_NOT_PAID", ref) in found("CHILD_NOT_PAID")
    planted(  # a cancelled child is not owed
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', "
                "cancelled_at = statement_timestamp(), cancelled_by_id = participant_id, "
                "cancellation_reason = 'Test' WHERE order_id = %s",
                [order_id],
            )
        ]
    )
    assert ("CHILD_NOT_PAID", ref) not in found("CHILD_NOT_PAID")


@pytest.mark.srs("AT-PAY-25")
@pytest.mark.srs("FR-ANL-16a", scope="infrastructure")
def test_row_3_an_expired_or_failed_order_that_still_holds_an_active_reservation(world):
    expired_id, _ = world.target()
    world.lapse(expired_id)
    assert expiry.expire_order(order_id=expired_id, correlation_id=uuid.uuid4()) is True
    # the real expiry leaves no ACTIVE reservation, so there is nothing to report
    assert (
        scalar(
            "SELECT count(*) FROM registrations_capacityreservation WHERE order_id = %s AND state = 'ACTIVE'",
            [expired_id],
        )
        == 0
    )
    assert orders.findings() == []
    order_id, ref = world.target()
    world.lapse(order_id)
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET state = 'EXPIRED', expired_at = reservation_expires_at WHERE id = %s",
                [order_id],
            )
        ]
    )
    assert ("ACTIVE_RESERVATION_ON_CLOSED", ref) in found()


@pytest.mark.srs("FR-ANL-16a", scope="infrastructure")
def test_row_4_an_order_paid_with_no_reservation_converted(world):
    order_id, ref, _ = paid_order(world)
    planted(
        [
            (
                "UPDATE registrations_capacityreservation SET state = 'RELEASED', release_reason = 'ORDER_FAILED' WHERE order_id = %s",
                [order_id],
            )
        ]
    )
    assert ("NO_CONVERTED_RESERVATION", ref) in found()


@pytest.mark.srs("AT-REG-22")
@pytest.mark.srs("FR-ANL-16a", scope="infrastructure")
def test_row_5_a_child_marked_paid_under_an_order_that_is_not_paid(world):
    order_id, ref, _ = paid_order(world)
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET state = 'AWAITING_PAYMENT', paid_at = NULL WHERE id = %s",
                [order_id],
            ),
            (
                "UPDATE registrations_capacityreservation SET state = 'ACTIVE', resolved_at = NULL WHERE order_id = %s",
                [order_id],
            ),
        ]
    )
    assert ("CHILD_PAID_NO_PAID_ORDER", ref) in found()


@pytest.mark.srs("FR-ANL-16a", "AT-PAY-23", scope="infrastructure")
def test_row_6_the_gateway_amount_differs_from_the_order_total(world):
    order_id, ref, payment = paid_order(world)
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET total_amount = total_amount + 500 WHERE id = %s",
                [order_id],
            )
        ]
    )
    mismatch = [f for f in orders.findings(check="GATEWAY_AMOUNT_MISMATCH") if f.order == ref]
    assert mismatch and mismatch[0].gateway_amount_paise == 60000 and mismatch[0].total_paise == 60500


def test_the_findings_are_ordered_by_check_then_reference_and_a_check_can_be_asked_for_alone(world):
    first = paid_order(world)
    second_world_order = world.target()
    for order_id in (first[0],):
        planted(
            [
                (
                    "UPDATE registrations_registrationorder SET total_amount = total_amount - 1 WHERE id = %s",
                    [order_id],
                )
            ]
        )
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET total_amount = 1 WHERE id = %s",
                [second_world_order[0]],
            )
        ]
    )
    ordered = [(f.check, f.order) for f in orders.findings()]
    assert ordered == sorted(ordered, key=lambda pair: (orders.ORDER_CHECKS.index(pair[0]), pair[1]))
    assert {c for c, _ in orders.findings(check="TOTAL_MISMATCH") and found("TOTAL_MISMATCH")} == {
        "TOTAL_MISMATCH"
    }


def test_row_1_reuses_the_registrations_verify_query_text():
    from apps.registrations import verify

    assert orders.TOTAL_MISMATCH_SQL is verify._ORDER_QUERIES[0][1]


def test_awaiting_payment_orders_are_counted_with_their_refs(world):
    order_id, ref = world.target()
    count, refs = orders.awaiting_payment_refs()
    assert count == 1 and refs == [ref]
    assert scalar("SELECT count(*) FROM registrations_registrationorder") == 1
