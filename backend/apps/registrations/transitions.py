"""The registration order's payment callbacks (S-6, S-7, S-8 SETTING; plan 4.6b CF-3 to CF-6, CF-11, CF-12).

Registered from `RegistrationsConfig.ready` via `payable.register_transition`. Each runs inside the payments
core's Tx-P, after `acquire()` (this app's own locks) and the payment/receipt locks. A business condition is a
`NotApplied`, a branch or a database bound, never an exception (plan 6.6): the receipt would stay RECEIVED and
every gateway retry would repeat it. Rows share the payment's correlation id (FR-AUD-2; seam amendment M-2).
"""

from __future__ import annotations

import logging

from apps.audit.service import SYSTEM
from apps.events.models import RegisterableEvent
from apps.ledger.engine import STAFF
from apps.payments.payables import Applied, NotApplied, PayableMisuse, PaymentView, Purpose, TargetLock

from . import capacity, clock, confirmation, expiry, failure, locks
from .models import CapacityReservation, OrderLineItem, Registration, RegistrationOrder
from .types import ActorType, HistoryCause, OrderState, RegistrationState, ReservationState

logger = logging.getLogger(__name__)


def _order(lock: TargetLock) -> RegistrationOrder:
    return RegistrationOrder.objects.get(pk=lock.target_id)


def _inconsistent(order: RegistrationOrder) -> bool:
    items = OrderLineItem.objects.filter(order_id=order.pk).count()
    active = CapacityReservation.objects.filter(
        order_id=order.pk, state=ReservationState.ACTIVE.value
    ).count()
    # 4.6c1: a team's accepted members hold their own rows on this order (no reservation); the places and the
    # line items are what must agree.
    pending = Registration.objects.filter(
        order_id=order.pk,
        state=RegistrationState.PENDING_PAYMENT.value,
        capacity_reservation_id__isnull=False,
    ).count()
    return not (items > 0 and active == items and pending == items)


# A payer who is no longer a PARTICIPANT cannot occur (review L-5): checkout needs REGISTER_FOR_EVENTS held by
# PARTICIPANT and no Phase 2 path changes a role (ED-C16 item 9), so ledger.lock() never raises LedgerMisuse.


def success(*, lock: TargetLock, payment: PaymentView) -> Applied | NotApplied:
    """S-6 (CONFIRM): PAID, or `NotApplied(reason)` (CF-5)."""
    if lock.purpose is not Purpose.CONFIRM:
        raise PayableMisuse("on_success needs a CONFIRM lock.")
    session = locks.take_session(lock.path)
    if session is None:
        raise PayableMisuse("The ledger session of this confirmation is missing or no longer live.")
    order = _order(lock)
    instant = clock.checkout_instant()  # once, after the order lock (A-M4, CF-4)
    reason = None
    paid_instant = instant
    if order.state != OrderState.AWAITING_PAYMENT.value:
        reason = f"ORDER_{order.state}"
    elif payment.payer_id != order.payer_id:
        reason = "PAYER_MISMATCH"
    elif payment.amount_paise != order.total_amount:
        reason = "AMOUNT_MISMATCH"
    elif _inconsistent(order):
        reason = "ORDER_INCONSISTENT"
    elif instant >= order.reservation_expires_at:
        reason = _lapsed_reason(order, payment, instant)
        if reason is None:  # paid in time (owner decision 16): the order is paid as of the notice
            paid_instant = payment.notice_received_at
    if reason is not None:
        logger.error("Payment %s was not applied to order %s: %s.", payment.ref, order.ref, reason)
        if reason.startswith("RESERVATION_LAPSED"):  # 4.6b review H-1: the order expires in this same Tx-P
            expiry.expire_locked(
                order, correlation_id=payment.correlation_id, payment_closed=0, require_lapsed=True
            )
        return NotApplied(reason)
    staff = session.actor.kind == STAFF
    confirmation.confirm_locked(
        order=order,
        session=session,
        instant=paid_instant,
        counted_at=instant,
        cause=HistoryCause.PAYMENT_SUCCEEDED,
        history_actor=ActorType.STAFF if staff else ActorType.SYSTEM,
        audit_actor=session.actor_account if staff else SYSTEM,
        correlation_id=payment.correlation_id,
        payment_ref=payment.ref,
    )
    return Applied()


def _lapsed_reason(order: RegistrationOrder, payment: PaymentView, instant) -> str | None:
    """The hold has passed. None when the capture still confirms the order: its signed notice was received
    before the hold ended (owner decision 16) and every line still fits its event. A lapsed reservation is not
    counted, so someone else may hold the place by now; then nothing is oversold and the payment is listed for
    Admin follow-up. The caller holds every event of the order (G8)."""
    noticed = payment.notice_received_at
    if noticed is None or noticed >= order.reservation_expires_at:  # CHECK: paid_at < the hold
        return "RESERVATION_LAPSED"
    events = RegisterableEvent.objects.filter(
        pk__in=OrderLineItem.objects.filter(order_id=order.pk).values("event_id"), cancelled_at__isnull=True
    )
    for event in events:
        if not capacity.has_room(event, capacity.live_count(event.pk, instant)):
            return "RESERVATION_LAPSED_EVENT_FULL"
    return None


def _fail(order: RegistrationOrder, payment: PaymentView, cause: HistoryCause) -> None:
    if order.state != OrderState.AWAITING_PAYMENT.value:
        logger.warning(
            "Payment %s ended %s but order %s is %s: nothing to release.",
            payment.ref,
            payment.state,
            order.ref,
            order.state,
        )
        return
    instant = clock.checkout_instant()
    if instant >= order.reservation_expires_at:  # the hold lapsed too: EXPIRED, whichever job ran first
        expiry.expire_locked(
            order, correlation_id=payment.correlation_id, payment_closed=0, require_lapsed=True
        )
        return
    failure.fail_locked(
        order,
        instant=instant,
        cause=cause,
        correlation_id=payment.correlation_id,
        payment_ref=payment.ref,
        payment_reason=payment.terminal_reason or "",
    )


def on_failure(*, lock: TargetLock, payment: PaymentView) -> None:
    """S-7 (FAIL)."""
    _fail(_order(lock), payment, HistoryCause.PAYMENT_FAILED)


def on_expired_setting(*, lock: TargetLock, payment: PaymentView) -> None:
    """S-8, `deadline_source = SETTING` (B-2): FAILED `PAYMENT_EXPIRED`, or EXPIRED if the hold lapsed too. A
    CONFIRM (Tx-P's expire-first), FAIL or EXPIRE lock is accepted (4.6b review M-1)."""
    if lock.purpose not in (Purpose.CONFIRM, Purpose.FAIL, Purpose.EXPIRE):
        raise PayableMisuse("on_expired needs a CONFIRM, FAIL or EXPIRE lock.")
    _fail(_order(lock), payment, HistoryCause.PAYMENT_EXPIRED)


def install() -> None:
    from . import payable

    payable.register_transition("success", success)
    payable.register_transition("failure", on_failure)
    payable.register_transition("expired_setting", on_expired_setting)
    payable.DEFAULTS.update(success=success, failure=on_failure, expired_setting=on_expired_setting)
