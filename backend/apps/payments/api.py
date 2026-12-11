"""The core API a payable's business app uses (adoption section 2: S-1, S-10, S-11).

A business app imports only this module and `apps.payments.payables`. It never writes a payments table: a
payment is inserted only by payment initiation, and moved by the payments core. The one write a payable asks
for is `close_open`, called from the payable's own close transaction (an expired reservation, a cancelled
order); it calls no handler back.
"""

from __future__ import annotations

import uuid

from apps.accounts.models import Account

from . import locking, registry, state
from .models import Payment
from .payables import (
    ClosedPayments,
    CloseReason,
    CloseTo,
    Payable,
    PayableMisuse,
    PaymentBusy,
    PaymentView,
    Purpose,
    TargetLock,
)
from .types import OPEN_STATES, Reason, Source
from .types import State as PayState

_CLOSE_REASON = {"EXPIRED": "TARGET_EXPIRED", "CANCELLED": "TARGET_CLOSED"}


def register(handler: Payable) -> None:
    """S-1. Register the payable for its target type from `RegistrationsConfig.ready`. A second handler for
    one type raises `ImproperlyConfigured`."""
    registry.register(handler)


def close_open(
    *,
    lock: TargetLock,
    to_state: CloseTo,
    reason: CloseReason,
    actor_id: int | None,
    correlation_id: uuid.UUID,
    skip_locked: bool,
) -> ClosedPayments:
    """S-10. Move the target's open (INITIATED and PENDING) payments to EXPIRED (`TARGET_EXPIRED`) or
    CANCELLED (`TARGET_CLOSED`), each with its history row and audit row, under the caller's own
    `acquire(CLOSE)` lock.

    No payment row is held on entry; the open payments are locked here, ascending id, `FOR NO KEY UPDATE`.
    With `skip_locked`, a payment that another transaction holds raises `PaymentBusy` (the caller skips and
    rolls back). `ClosedPayments.succeeded` is the target's SUCCESS payment if it has one: the caller then
    logs and does not expire or cancel the target. No handler callback is made (H-6)."""
    locking.require_live(lock)
    locking.require_purpose(lock, Purpose.CLOSE)
    if _CLOSE_REASON.get(to_state) != reason:
        raise PayableMisuse(
            "close_open: to_state and reason do not match (EXPIRED/TARGET_EXPIRED, CANCELLED/TARGET_CLOSED)."
        )
    actor = None
    if actor_id is not None:
        actor = Account.objects.filter(pk=actor_id).first()
        if actor is None:
            raise PayableMisuse("close_open: the actor does not exist.")
    open_ids = list(
        Payment.objects.filter(
            target_type=lock.target_type, target_id=lock.target_id, state__in=[s.value for s in OPEN_STATES]
        )
        .order_by("id")
        .values_list("id", flat=True)
    )
    held: list[Payment] = []
    for payment_id in open_ids:
        row = locking.lock_payment(payment_id, skip_locked=skip_locked)
        if row is None:
            still_open = Payment.objects.filter(
                pk=payment_id, state__in=[s.value for s in OPEN_STATES]
            ).exists()
            if skip_locked and still_open:
                raise PaymentBusy(f"payment {payment_id} is held by another transaction")
            continue
        if row.state in {s.value for s in OPEN_STATES}:  # re-read under the lock
            held.append(row)
    closed: list[PaymentView] = []
    target_state = PayState(to_state)
    for row in held:
        before = row.state
        moved = state.move(
            row,
            target_state,
            source=Source.TARGET_CLOSE,
            reason=reason,
            actor_id=actor_id,
            correlation_id=correlation_id,
            fields={"terminal_reason": Reason(reason).value},
        )
        state.audit_change(
            moved,
            from_state=before,
            source=Source.TARGET_CLOSE,
            reason=reason,
            actor=actor,
            correlation_id=correlation_id,
        )
        closed.append(state.payment_view(moved, correlation_id=correlation_id))
    return ClosedPayments(
        closed=tuple(closed),
        succeeded=succeeded_payment(target_type=lock.target_type, target_id=lock.target_id),
    )


def open_payment(*, target_type: str, target_id: int) -> PaymentView | None:
    """S-11. The target's INITIATED or PENDING payment, or None. A plain read."""
    row = (
        Payment.objects.filter(
            target_type=str(target_type), target_id=target_id, state__in=[s.value for s in OPEN_STATES]
        )
        .order_by("-id")
        .first()
    )
    return None if row is None else state.payment_view(row)


def succeeded_payment(*, target_type: str, target_id: int) -> PaymentView | None:
    """S-11. The target's SUCCESS payment, or None. A plain read."""
    row = Payment.objects.filter(target_type=str(target_type), target_id=target_id, state="SUCCESS").first()
    return None if row is None else state.payment_view(row)


def payments_for_target(*, target_type: str, target_id: int) -> tuple[PaymentView, ...]:
    """S-11. Every payment the target has had, newest first. A plain read."""
    rows = Payment.objects.filter(target_type=str(target_type), target_id=target_id).order_by("-id")
    return tuple(state.payment_view(row) for row in rows)
