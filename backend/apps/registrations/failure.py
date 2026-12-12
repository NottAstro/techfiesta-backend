"""Failure of an unpaid order (plan 4.6b CF-11, CF-12; OD-18 (a), SD-120 B6; slice 4.6b1a).

`fail_locked`: the caller holds the order `FOR NO KEY UPDATE` (and G1). The order AWAITING_PAYMENT -> FAILED
(`failed_at`), one history row, every ACTIVE reservation RELEASED `ORDER_FAILED` (one statement, one
`resolved_at`), every PENDING_PAYMENT child VOID `ORDER_FAILED`, audit. No retry: the order cannot be paid
again, the participant submits a new registration (capacity is checked again).

No `close_open`: the failing payment is already terminal when the callback runs, and no other payment of the
order can be open (one open payment per target, by 4.5). No event lock: like expiry (CK-7 (a), CK-14),
`places_reserved` lags until a recount, safe because a lapsed or released reservation is live nowhere.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.service import SYSTEM

from . import team_end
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

FAIL_REASON = "The payment failed."
EXPIRE_REASON = "The payment expired before it was confirmed."


def fail_locked(
    order: RegistrationOrder,
    *,
    instant: datetime,
    cause: HistoryCause,
    correlation_id: uuid.UUID,
    payment_ref: str,
    payment_reason: str,
) -> None:
    if cause not in (HistoryCause.PAYMENT_FAILED, HistoryCause.PAYMENT_EXPIRED):
        raise ValueError("fail_locked takes PAYMENT_FAILED or PAYMENT_EXPIRED.")
    reason = FAIL_REASON if cause is HistoryCause.PAYMENT_FAILED else EXPIRE_REASON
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
        release_reason=ReleaseReason.ORDER_FAILED.value,
    )
    Registration.objects.filter(pk__in=[r.pk for r in registrations]).update(
        state=RegistrationState.VOID.value,
        voided_at=instant,
        void_reason=VoidReason.ORDER_FAILED.value,
        updated_at=instant,
    )
    RegistrationOrder.objects.filter(pk=order.pk, state=OrderState.AWAITING_PAYMENT.value).update(
        state=OrderState.FAILED.value, failed_at=instant
    )
    OrderStateChange.objects.create(
        order_id=order.pk,
        from_state=OrderState.AWAITING_PAYMENT.value,
        to_state=OrderState.FAILED.value,
        cause=cause.value,
        actor_type=ActorType.SYSTEM.value,
        correlation_id=correlation_id,
        created_at=instant,
    )
    payer = Account.objects.get(pk=order.payer_id)
    # 4.6c1 TM-19: the order's teams end with it (every live slot EXPIRED `ORDER_FAILED`, keys purged); the
    # accepted members were locked at G1 by `acquire` (review M-2).
    team_end.end_for_order(
        order=order,
        reason=ExpireReason.ORDER_FAILED,
        instant=instant,
        correlation_id=correlation_id,
        leader=payer,
    )
    audit.record(
        AuditAction.REGISTRATION_ORDER_FAILED,
        actor=SYSTEM,
        correlation_id=correlation_id,
        participant=payer,
        target=("registration_order", order.ref),
        reason=reason,
        previous_status=OrderState.AWAITING_PAYMENT.value,
        new_status=OrderState.FAILED.value,
        metadata={
            "order": order.ref,
            "payment": payment_ref,
            "cause": cause.value,
            "payment_reason": payment_reason,
            "released": [r.event.ref for r in released],
        },
    )
    for registration in registrations:
        audit.record(
            AuditAction.REGISTRATION_VOIDED,
            actor=SYSTEM,
            correlation_id=correlation_id,
            participant=registration.participant,  # a member's row names the member (review M-2)
            target=("registration", registration.ref),
            event_ref=registration.event.ref,
            reason=reason,
            previous_status=RegistrationState.PENDING_PAYMENT.value,
            new_status=RegistrationState.VOID.value,
            metadata={"order": order.ref, "void_reason": VoidReason.ORDER_FAILED.value},
        )
