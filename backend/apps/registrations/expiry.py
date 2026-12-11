"""Expiry of an unpaid order (plan section 7; adoption section 2; CK-14, CK-15; FR-REG-5c, 13; OD-18 (a)).

`expire_order(*, order_id, correlation_id)` (L2) is `acquire(CLOSE, skip_locked)` plus `_expire_locked()`. The
second is shared with the payable seam's S-8 TARGET path (a payment whose deadline is the order's). Nothing
here waits: the payer is taken `FOR KEY SHARE SKIP LOCKED`, then the order `FOR NO KEY UPDATE SKIP LOCKED`
(busy means skip), and the job never locks an event row; the counters are freshened by the recount pass in
`tasks.py` and by every checkout's own recount.

When the order lapses (FR-REG-5c): every ACTIVE reservation is RELEASED (`ORDER_EXPIRED`, one statement, one
`resolved_at`); every PENDING_PAYMENT registration is VOID (`ORDER_EXPIRED`, OD-18 (a)); the order is EXPIRED;
one history row (`RESERVATION_LAPSED`, SYSTEM); audit. No email is sent (FR-CNT-13 lists none).

Payments: the payments app closes an open payment of the order through its own `close_open` (seam S-10),
installed as `close_payments` by `payable.py`. Until then (and for an order that never had one) the default
closes nothing.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.service import SYSTEM

from . import clock, locks
from .models import CapacityReservation, OrderStateChange, Registration, RegistrationOrder
from .types import (
    ActorType,
    HistoryCause,
    OrderState,
    RegistrationState,
    ReleaseReason,
    ReservationState,
    VoidReason,
)

logger = logging.getLogger(__name__)

REASON = "The unpaid registration hold lapsed."


@dataclass(frozen=True)
class LockedOrder:
    """An order held `FOR NO KEY UPDATE` (and its payer `FOR KEY SHARE`), read after both locks."""

    order: RegistrationOrder


class Skip(Exception):  # noqa: N818  (control flow, not an error)
    """Leave this order for the next run: a payment is busy, or a payment already succeeded."""


def close_payments(locked: LockedOrder, *, correlation_id: uuid.UUID) -> int:
    """Close the order's open payment (seam S-10). The default has none to close; `payable.py` replaces it.
    Returns the number closed. Raises `Skip` to leave the order alone."""
    return 0


def set_payment_closer(closer: Callable[..., int] | None) -> None:
    global close_payments  # noqa: PLW0603
    close_payments = closer if closer is not None else _no_payments


def _no_payments(locked: LockedOrder, *, correlation_id: uuid.UUID) -> int:
    return 0


def acquire(order_id: int, *, skip_locked: bool, payer_held: bool = False) -> LockedOrder | None:
    """G1 then G12 for one order: the payer `FOR KEY SHARE`, the order `FOR NO KEY UPDATE`, each `SKIP LOCKED`
    on request; None when the order is absent or busy. The order is read after the lock. `payer_held` is the
    checkout's inline expiry (CK-15), which already holds G1."""
    payer_id = RegistrationOrder.objects.filter(pk=order_id).values_list("payer_id", flat=True).first()
    if payer_id is None:
        return None
    if not payer_held and not locks.lock_payer(payer_id, skip_locked=skip_locked):
        return None
    if not locks.lock_order(order_id, skip_locked=skip_locked):
        return None
    return LockedOrder(RegistrationOrder.objects.get(pk=order_id))


def expire_order(*, order_id: int, correlation_id: uuid.UUID) -> bool:
    """The job's path: True when the order was expired by this call. Must run in its own transaction."""
    with transaction.atomic():
        locked = acquire(order_id, skip_locked=True)
        if locked is None:
            return False
        try:
            return _expire_locked(locked, correlation_id=correlation_id)
        except Skip:
            transaction.set_rollback(True)
            return False


def expire_inline(*, order_id: int, correlation_id: uuid.UUID) -> bool:
    """CK-15: the checkout's own lapsed order, payer already held; the order and its payment `SKIP LOCKED`."""
    with transaction.atomic():
        locked = acquire(order_id, skip_locked=True, payer_held=True)
        if locked is None:
            return False
        try:
            return _expire_locked(locked, correlation_id=correlation_id)
        except Skip:
            transaction.set_rollback(True)
            return False


def _expire_locked(locked: LockedOrder, *, correlation_id: uuid.UUID) -> bool:
    """Expire the locked order if it is AWAITING_PAYMENT and has lapsed; False (writing nothing) otherwise."""
    order = locked.order
    if order.state != OrderState.AWAITING_PAYMENT.value:
        return False
    instant = clock.checkout_instant()
    if instant < order.reservation_expires_at:
        return False
    closed = close_payments(locked, correlation_id=correlation_id)
    registrations = list(
        Registration.objects.filter(order_id=order.pk, state=RegistrationState.PENDING_PAYMENT.value)
        .select_related("event")
        .order_by("id")
    )
    released = list(
        CapacityReservation.objects.filter(order_id=order.pk, state=ReservationState.ACTIVE.value)
        .select_related("event")
        .order_by("event_id")
    )
    CapacityReservation.objects.filter(order_id=order.pk, state=ReservationState.ACTIVE.value).update(
        state=ReservationState.RELEASED.value,
        resolved_at=instant,
        release_reason=ReleaseReason.ORDER_EXPIRED.value,
    )
    Registration.objects.filter(pk__in=[r.pk for r in registrations]).update(
        state=RegistrationState.VOID.value,
        voided_at=instant,
        void_reason=VoidReason.ORDER_EXPIRED.value,
        updated_at=instant,
    )
    order.state = OrderState.EXPIRED.value
    order.expired_at = instant
    order.save(update_fields=["state", "expired_at"])
    OrderStateChange.objects.create(
        order_id=order.pk,
        from_state=OrderState.AWAITING_PAYMENT.value,
        to_state=OrderState.EXPIRED.value,
        cause=HistoryCause.RESERVATION_LAPSED.value,
        actor_type=ActorType.SYSTEM.value,
        correlation_id=correlation_id,
        created_at=instant,
    )
    _record(order, registrations, released, closed, correlation_id=correlation_id)
    return True


def _record(order, registrations, released, closed: int, *, correlation_id: uuid.UUID) -> None:
    from apps.accounts.models import Account

    payer = Account.objects.get(pk=order.payer_id)
    audit.record(
        AuditAction.REGISTRATION_ORDER_EXPIRED,
        actor=SYSTEM,
        correlation_id=correlation_id,
        participant=payer,
        target=("registration_order", order.ref),
        reason=REASON,
        previous_status=OrderState.AWAITING_PAYMENT.value,
        new_status=OrderState.EXPIRED.value,
        metadata={
            "order": order.ref,
            "released": [r.event.ref for r in released],
            "payment_closed": closed,
        },
    )
    for registration in registrations:
        audit.record(
            AuditAction.REGISTRATION_VOIDED,
            actor=SYSTEM,
            correlation_id=correlation_id,
            participant=payer,
            target=("registration", registration.ref),
            event_ref=registration.event.ref,
            reason=REASON,
            previous_status=RegistrationState.PENDING_PAYMENT.value,
            new_status=RegistrationState.VOID.value,
            metadata={"order": order.ref, "void_reason": VoidReason.ORDER_EXPIRED.value},
        )


def lapsed_candidates(limit: int, *, now: datetime | None = None) -> list[tuple[int, str]]:
    """The job's plain read: AWAITING orders whose hold has passed, oldest first "
    "(`registrations_order_due_idx`)."""
    from django.db.models.functions import Now

    rows = (
        RegistrationOrder.objects.filter(
            state=OrderState.AWAITING_PAYMENT.value, reservation_expires_at__lte=now or Now()
        )
        .order_by("reservation_expires_at", "id")
        .values_list("id", "ref")[:limit]
    )
    return list(rows)
