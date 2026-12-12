# ruff: noqa: E501, S608
"""TEST-ONLY: the world the payable contract suite C-1 to C-8 (`tests/payments/payable_contract.py`) drives the
REAL `REGISTRATION_ORDER` handler through, and the probe transitions that stand in for slice 4.6b's callbacks
(plan 14.1: success is PAID and conversion, failure is FAILED through the release step)."""

from __future__ import annotations

import uuid
from pathlib import Path

from django.db import connection

from apps.payments.payables import Applied
from apps.registrations import checkout, payable, qr
from apps.registrations import selection as payload
from apps.registrations.models import CapacityReservation, OrderPayment, Registration, RegistrationOrder
from tests.ledger.helpers import sqlstate
from tests.payments.schema_helpers import insert_payment
from tests.registrations.helpers import lapse, make_event, make_participant, planted

LOG: list[tuple[str, str]] = []


class LoggingPayable(payable.RegistrationOrderPayable):
    """The real handler, plus a log of the callbacks that returned (a callback that raised logs nothing)."""

    def on_success(self, *, lock, payment):
        result = super().on_success(lock=lock, payment=payment)
        LOG.append(("success", payment.ref))
        return result

    def on_failure(self, *, lock, payment):
        super().on_failure(lock=lock, payment=payment)
        LOG.append(("failure", payment.ref))

    def on_expired(self, *, lock, payment):
        super().on_expired(lock=lock, payment=payment)
        LOG.append(("expired", payment.ref))


def probe_success(*, lock, payment):
    """Stands in for 4.6b's confirmation: the order is PAID (before its expiry, as the CHECK demands), the
    reservations CONVERTED and the registrations CONFIRMED and paid."""
    order = RegistrationOrder.objects.get(pk=lock.target_id)
    from apps.payments.payables import NotApplied

    if order.state != "AWAITING_PAYMENT":
        return NotApplied("ORDER_NOT_AWAITING")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT statement_timestamp() >= reservation_expires_at FROM registrations_registrationorder WHERE id = %s",
            [order.pk],
        )
        if cursor.fetchone()[
            0
        ]:  # the callback's own re-check: a lapsed hold is never paid (the CHECK says so)
            return NotApplied("RESERVATION_LAPSED")
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE registrations_registrationorder SET state = 'PAID', paid_at = statement_timestamp() WHERE id = %s",
            [order.pk],
        )
        cursor.execute(
            "UPDATE registrations_capacityreservation SET state = 'CONVERTED', resolved_at = statement_timestamp() "
            "WHERE order_id = %s AND state = 'ACTIVE'",
            [order.pk],
        )
        cursor.execute(
            "SELECT id FROM registrations_registration WHERE order_id = %s AND state = 'PENDING_PAYMENT'",
            [order.pk],
        )
        for (registration_id,) in cursor.fetchall():
            # Deliberate change (4.6b1a, M-3): a CONFIRMED row carries confirmed_at, coins and a token.
            cursor.execute(
                "UPDATE registrations_registration SET state = 'CONFIRMED', is_paid = true, "
                "paid_at = statement_timestamp(), confirmed_at = statement_timestamp(), "
                "base_coins_awarded = 0, qr_token = %s WHERE id = %s",
                [qr.new_token(), registration_id],
            )
    return Applied()


def probe_failure(*, lock, payment):
    return None


def probe_expired_setting(*, lock, payment):
    return None


def install_probes() -> None:
    payable.register_transition("success", probe_success)
    payable.register_transition("failure", probe_failure)
    payable.register_transition("expired_setting", probe_expired_setting)


def remove_probes() -> None:
    for kind in payable.TRANSITION_KINDS:
        payable.register_transition(kind, None)


class OrderWorld:
    target_table = "registrations_registrationorder"
    handler_module = Path(payable.__file__)

    def __init__(self, handler: LoggingPayable) -> None:
        self.handler = handler
        self._payer = make_participant()

    def payer(self):
        return self._payer

    def _order(self, payer, amount_paise: int) -> RegistrationOrder:
        event = make_event(fee=amount_paise)
        outcome = checkout.submit(
            payer_id=payer.pk,
            entries=payload.Selection((payload.Entry(event.slug, None),), amount_paise),
            request_key=f"world-{uuid.uuid4().hex[:20]}",
            correlation_id=uuid.uuid4(),
        )
        return outcome.order

    def target(self, *, amount_paise: int = 60000, deadline_in_seconds: float | None = None):
        order = self._order(self._payer, amount_paise)
        if deadline_in_seconds is not None:
            shift = (order.reservation_expires_at - order.created_at).total_seconds() - deadline_in_seconds
            planted(
                [
                    (
                        "WITH o AS (UPDATE registrations_registrationorder SET created_at = created_at - %s * interval '1 second', "
                        "reservation_expires_at = reservation_expires_at - %s * interval '1 second' WHERE id = %s RETURNING id), "
                        "r AS (UPDATE registrations_capacityreservation SET created_at = created_at - %s * interval '1 second', "
                        "expires_at = expires_at - %s * interval '1 second' WHERE order_id = %s RETURNING id) "
                        "SELECT (SELECT count(*) FROM o) + (SELECT count(*) FROM r)",
                        [shift, shift, order.pk, shift, shift, order.pk],
                    )
                ]
            )
        return order.pk, order.ref

    def lapse(self, target_id: int) -> None:
        lapse(RegistrationOrder.objects.get(pk=target_id))

    def mark_paid(self, target_id: int) -> None:
        planted(
            [
                (
                    "UPDATE registrations_registrationorder SET state = 'PAID', "
                    "paid_at = reservation_expires_at - interval '1 second' WHERE id = %s",
                    [target_id],
                )
            ]
        )

    def state_of(self, target_id: int) -> str:
        return RegistrationOrder.objects.get(pk=target_id).state

    def callbacks(self, event: str | None = None) -> list:
        return [row for row in LOG if event is None or row[0] == event]

    def link_count(self, target_id: int) -> int:
        return OrderPayment.objects.filter(order_id=target_id).count()

    def foreign_ref(self) -> str:
        other = make_participant()
        return self._order(other, 5000).ref

    def assert_link_constraints(self) -> None:
        owner = self._payer
        first, second = self._order(owner, 7000).pk, self._order(owner, 8000).pk
        mine = insert_payment(
            owner.pk,
            target_type=payable.RegistrationOrderPayable.target_type,
            flow="REGISTRATION",
            target_id=first,
        )
        insert = (
            "INSERT INTO registrations_orderpayment (order_id, payment_id, target_type) VALUES (%s, %s, %s)"
        )
        kind = payable.RegistrationOrderPayable.target_type
        assert sqlstate(insert, [second, mine, kind]) == "23503"  # a cross-order link
        assert sqlstate(insert, [first, mine, "TOPUP"]) in ("23503", "23514")  # a cross-type link
        assert sqlstate(insert, [first, mine, kind]) is None
        assert sqlstate(insert, [first, mine, kind]) == "23505"  # a second link to one payment
        assert Registration.objects.count() and CapacityReservation.objects.count()


def planted_awaiting(order_id: int) -> None:
    """Put an order back to AWAITING_PAYMENT after a probe success (the guard triggers are off in `planted`)."""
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
            (
                "UPDATE registrations_registration SET state = 'PENDING_PAYMENT', is_paid = false, paid_at = NULL, "
                "confirmed_at = NULL, base_coins_awarded = NULL, qr_token = NULL "
                "WHERE order_id = %s",
                [order_id],
            ),
        ]
    )


def install_probe_not_applied() -> None:
    from apps.payments.payables import NotApplied

    payable.register_transition("success", lambda *, lock, payment: NotApplied("PROBE_REFUSED"))
