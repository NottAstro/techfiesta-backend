"""Expiry of an unpaid order (plan section 7; adoption section 2; CK-14, CK-15, L2; FR-REG-5c, 13; OD-18 (a)).

`expire_order(*, order_id, correlation_id)` is `acquire(CLOSE, skip_locked)` plus the closing of the
order's open
payment (seam S-10) plus `expire_locked()`. `expire_locked` is shared with the payable seam's S-8 TARGET path
(`payable.py`: a payment whose deadline is the order's). Nothing here waits: the payer is taken
`FOR KEY SHARE SKIP LOCKED`, then the order `FOR NO KEY UPDATE SKIP LOCKED` (busy means skip), then the open
payment through `close_open(skip_locked=True)`, and the job never locks an event row; the counters are
freshened
by the recount pass in `tasks.py` and by every checkout's own recount.

When the order lapses (FR-REG-5c): every ACTIVE reservation is RELEASED (`ORDER_EXPIRED`, one statement, one
`resolved_at`); every PENDING_PAYMENT registration is VOID (`ORDER_EXPIRED`, OD-18 (a)); the order is EXPIRED;
one history row (`RESERVATION_LAPSED`, SYSTEM); audit. No email is sent (FR-CNT-13 lists none).

A SUCCESS payment (coordinator rule, SD-120 B3): if its `applied_outcome` is APPLIED or not yet recorded the
order is left alone (an ERROR is logged: the money moved and the order should be PAID); if it is
NOT_APPLIED the
order still expires through this same helper, and that payment is not closed (it is already terminal; 4.5's
reconciliation lists it as SUCCESS_NOT_APPLIED).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from django.db import transaction

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.service import SYSTEM
from apps.payments import api
from apps.payments.payables import PaymentBusy, PaymentView, Purpose, TargetType, target_locked

from . import clock, locks, team_end
from .models import CapacityReservation, OrderStateChange, Registration, RegistrationOrder
from .types import (
    ActorType,
    ExpireReason,
    HistoryCause,
    OrderState,
    RegistrationState,
    ReleaseReason,
    ReservationState,
    VoidReason,
)

logger = logging.getLogger(__name__)

REASON = "The unpaid registration hold lapsed."
TARGET = TargetType.REGISTRATION_ORDER.value
NOT_APPLIED = "NOT_APPLIED"


def _blocks_expiry(payment: PaymentView | None) -> bool:
    """A SUCCESS payment keeps the order from expiring unless its callback recorded NOT_APPLIED."""
    return payment is not None and payment.applied_outcome != NOT_APPLIED


def acquire(
    order_id: int, *, skip_locked: bool, payer_held: bool = False, held_accounts: set[int] | None = None
) -> RegistrationOrder | None:
    """The CLOSE lock of one order (S-3), or None when it is absent or busy. `payer_held` is the checkout's
    inline expiry (CK-15), which already holds G1 (`held_accounts`: the accounts that pass locked; an order
    with an accepted member outside it is left for the job, 4.6c1 review M-2)."""
    if payer_held:
        return locks.lock_order_only(order_id, skip_locked=skip_locked, held_accounts=held_accounts)
    return locks.acquire_target(order_id, actor_id=None, skip_locked=skip_locked)


def expire_order(*, order_id: int, correlation_id: uuid.UUID) -> bool:
    """The job's path: True when this call expired the order. Run it in its own transaction."""
    return _close_and_expire(order_id, correlation_id, payer_held=False)


def expire_inline(*, order_id: int, correlation_id: uuid.UUID, held_accounts: set[int] | None = None) -> bool:
    """CK-15: the checkout's own lapsed order, payer already held; the order and its payment `SKIP LOCKED`."""
    return _close_and_expire(order_id, correlation_id, payer_held=True, held_accounts=held_accounts)


def _close_and_expire(
    order_id: int,
    correlation_id: uuid.UUID,
    *,
    payer_held: bool,
    held_accounts: set[int] | None = None,
) -> bool:
    with transaction.atomic():
        order = acquire(order_id, skip_locked=True, payer_held=payer_held, held_accounts=held_accounts)
        if order is None:
            return False
        if order.state != OrderState.AWAITING_PAYMENT.value or clock.checkout_instant() < (
            order.reservation_expires_at
        ):
            return False
        succeeded = api.succeeded_payment(target_type=TARGET, target_id=order.pk)
        if _blocks_expiry(succeeded):
            _log_success_on_awaiting(order)
            return False
        closed = 0
        if succeeded is None:
            lock = target_locked(
                target_type=TARGET, target_id=order.pk, payer_id=order.payer_id, purpose=Purpose.CLOSE
            )
            try:
                result = api.close_open(
                    lock=lock,
                    to_state="EXPIRED",
                    reason="TARGET_EXPIRED",
                    actor_id=None,
                    correlation_id=correlation_id,
                    skip_locked=True,
                )
            except PaymentBusy:
                transaction.set_rollback(True)
                return False
            if _blocks_expiry(result.succeeded):  # a success appeared between the two reads
                _log_success_on_awaiting(order)
                transaction.set_rollback(True)
                return False
            closed = len(result.closed)
        return expire_locked(order, correlation_id=correlation_id, payment_closed=closed, require_lapsed=True)


def _log_success_on_awaiting(order: RegistrationOrder) -> None:
    logger.error(
        "Order %s is AWAITING_PAYMENT but its payment succeeded: it is left for reconciliation.", order.ref
    )


def expire_locked(
    order: RegistrationOrder,
    *,
    correlation_id: uuid.UUID,
    payment_closed: int = 0,
    require_lapsed: bool = True,
) -> bool:
    """Expire the order (which the caller holds `FOR NO KEY UPDATE`) if it is AWAITING_PAYMENT, and, with
    `require_lapsed`, only once its hold has passed; False (writing nothing) otherwise. The payable's S-8
    TARGET path passes `require_lapsed=False`: the payment's deadline is the order's, and the payments core
    judged it passed."""
    order = RegistrationOrder.objects.get(pk=order.pk)  # as stored now, after the lock
    if order.state != OrderState.AWAITING_PAYMENT.value:
        return False
    instant = clock.checkout_instant()
    if require_lapsed and instant < order.reservation_expires_at:
        return False
    registrations = list(
        Registration.objects.filter(order_id=order.pk, state=RegistrationState.PENDING_PAYMENT.value)
        .select_related("event", "participant")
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
    # 4.6c1 TM-19 (ED-07 "purged at VOID"): the order's teams end with it, under the order lock held here; the
    # children above are already VOID. Every account referenced was locked at G1 (review M-2).
    team_end.end_for_order(
        order=order,
        reason=ExpireReason.ORDER_EXPIRED,
        instant=instant,
        correlation_id=correlation_id,
        leader=_payer_of(order),
    )
    OrderStateChange.objects.create(
        order_id=order.pk,
        from_state=OrderState.AWAITING_PAYMENT.value,
        to_state=OrderState.EXPIRED.value,
        cause=HistoryCause.RESERVATION_LAPSED.value,
        actor_type=ActorType.SYSTEM.value,
        correlation_id=correlation_id,
        created_at=instant,
    )
    _record(order, registrations, released, payment_closed, correlation_id=correlation_id)
    return True


def _payer_of(order):
    from apps.accounts.models import Account

    return Account.objects.get(pk=order.payer_id)


def _record(order, registrations, released, closed: int, *, correlation_id: uuid.UUID) -> None:
    payer = _payer_of(order)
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
        # Review M-2: a member's registration names the member (locked at G1 with the payer), not the payer.
        participant = payer if registration.participant_id == payer.pk else registration.participant
        audit.record(
            AuditAction.REGISTRATION_VOIDED,
            actor=SYSTEM,
            correlation_id=correlation_id,
            participant=participant,
            target=("registration", registration.ref),
            event_ref=registration.event.ref,
            reason=REASON,
            previous_status=RegistrationState.PENDING_PAYMENT.value,
            new_status=RegistrationState.VOID.value,
            metadata={"order": order.ref, "void_reason": VoidReason.ORDER_EXPIRED.value},
        )


def lapsed_candidates(limit: int, *, now: datetime | None = None) -> list[tuple[int, str]]:
    """The job's plain read: AWAITING orders whose hold has passed, oldest first
    (`registrations_order_due_idx`)."""
    from django.db.models.functions import Now

    rows = (
        RegistrationOrder.objects.filter(
            state=OrderState.AWAITING_PAYMENT.value, reservation_expires_at__lte=now or Now()
        )
        .order_by("reservation_expires_at", "id")
        .values_list("id", "ref")[:limit]
    )
    return list(rows)
