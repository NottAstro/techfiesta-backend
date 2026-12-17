"""Applying a stored webhook receipt to its payment: Tx-P (plan section 6.2 step 6; adoption section 3).

**This module is the only writer of the SUCCESS state** (PY-14, FR-API-24, FR-PAY-5): an AST guard proves that
no other module names it, and that only the webhook service and `reconcile.apply_missed` call `process()`.

Lock order, in one transaction (the core locks nothing before `acquire()`, P-1):

    handler.acquire(CONFIRM | FAIL)  ->  the payment row  ->  the receipt row  ->  the callback's writes
    ->  history  ->  audit

Everything is decided under those locks, so a retried webhook, the reprocessing job, the expiry job and an
Admin's `apply_missed` all converge on one end state (FR-PAY-7):

* a capture whose signed notice was RECEIVED on or before `expires_at` is on time however late it is processed
  (owner decision 16; `notices`);
* any other capture at or after `expires_at` first moves the payment to EXPIRED and runs the
  payable's `on_expired`, then records LATE_CAPTURE, whichever of the job and the webhook ran first
  (H-2, C-5);
* a late capture of the right order and amount is reported to the payable (`on_late_capture`, optional), so
  that the payer can be told; it can run more than once per payment, so the payable keeps it idempotent;
* DUPLICATE_CAPTURE, ORDER_MISMATCH and AMOUNT_MISMATCH are classified before any UPDATE and never applied;
* `on_success` runs at most once per payment, after the state change and its history row (H-5); a business
  refusal is `NotApplied`, never an exception; an exception rolls everything back, the receipt stays RECEIVED
  and the gateway (or the reprocessing job) tries again.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, replace
from datetime import datetime

from django.db import transaction
from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.db.timeouts import local_timeouts

from . import clock, locking, notices, registry, state
from .models import Payment, WebhookReceipt
from .payables import (
    Applied,
    NotApplied,
    Payable,
    PayableMisuse,
    PayableNotReady,
    Purpose,
    TargetLock,
)
from .types import (
    BODYLESS_OUTCOMES,
    DeadlineSource,
    EventKind,
    Reason,
    ReceiptOutcome,
    Source,
    State,
)

logger = logging.getLogger(__name__)

LOCK_TIMEOUT_SECONDS = (
    5  # review M-4: a short local lock_timeout; the reprocessing job picks up what it skips
)
STATE_EVENTS = (EventKind.CAPTURED, EventKind.ORDER_FAILED, EventKind.CANCELLED)


@dataclass(frozen=True)
class ProcessResult:
    outcome: str  # the receipt's final outcome (a ReceiptOutcome value)
    payment_state: str | None


class ProcessingError(Exception):
    """A programming or data error that must not be answered as success."""


@dataclass
class _Context:
    handler: Payable
    lock: TargetLock
    payment: Payment
    receipt: WebhookReceipt
    source: Source
    actor: Account | None
    correlation_id: uuid.UUID
    now: object


def process(
    *,
    receipt_id: int,
    source: Source,
    actor_id: int | None = None,
    correlation_id: uuid.UUID | None = None,
    skip_locked: bool = False,
) -> ProcessResult | None:
    """Decide one RECEIVED receipt in its own transaction (retried once on a deadlock or serialisation
    failure). Returns None when `skip_locked` and something was busy (the caller tries again later).

    Raises `PayableNotReady` (the receipt stays RECEIVED), `OperationalError` for a lock or statement timeout
    (the receipt stays RECEIVED), and `PayableMisuse` for a broken payable."""
    correlation = correlation_id or uuid.uuid4()
    return retry_on_conflict(
        lambda: _process_once(
            receipt_id=receipt_id,
            source=Source(source),
            actor_id=actor_id,
            correlation_id=correlation,
            skip_locked=skip_locked,
        )
    )


def _process_once(
    *, receipt_id: int, source: Source, actor_id: int | None, correlation_id: uuid.UUID, skip_locked: bool
) -> ProcessResult | None:
    with transaction.atomic(), local_timeouts(lock=LOCK_TIMEOUT_SECONDS):
        receipt = WebhookReceipt.objects.filter(pk=receipt_id).first()
        if receipt is None:
            raise ProcessingError("There is no such receipt.")
        if receipt.outcome != ReceiptOutcome.RECEIVED:
            return ProcessResult(receipt.outcome, None)
        if receipt.payment_id is None:  # CHECK rcpt_outcome_shape: an unmatched receipt is never RECEIVED
            raise ProcessingError("A RECEIVED receipt names its payment.")
        kind = EventKind(receipt.event_kind)
        actor = None
        if actor_id is not None:
            actor = Account.objects.filter(pk=actor_id).first()
            if actor is None:
                raise PayableMisuse("The acting account does not exist.")
        if kind not in STATE_EVENTS:
            return _decide_without_state(receipt, kind, skip_locked, actor, correlation_id)
        plain = Payment.objects.get(pk=receipt.payment_id)
        handler = registry.get(plain.target_type)
        if handler is None:
            raise PayableNotReady(f"No payable is registered for {plain.target_type}.")
        purpose = Purpose.CONFIRM if kind is EventKind.CAPTURED else Purpose.FAIL
        lock = handler.acquire(
            target_id=plain.target_id, purpose=purpose, actor_id=actor_id, skip_locked=skip_locked
        )
        if lock is None:
            if skip_locked:
                return None
            raise PayableMisuse("The payment's target does not exist.")
        locking.require_live(lock, target_type=plain.target_type, target_id=plain.target_id)
        locking.require_purpose(lock, purpose)
        payment = locking.lock_payment(plain.pk, skip_locked=skip_locked)
        if payment is None:
            if skip_locked:
                return None
            raise ProcessingError("The payment vanished.")
        receipt = locking.lock_receipt(receipt_id, skip_locked=skip_locked)
        if receipt is None:
            return None
        if receipt.outcome != ReceiptOutcome.RECEIVED:  # decided while we waited
            return ProcessResult(receipt.outcome, payment.state)
        ctx = _Context(handler, lock, payment, receipt, source, actor, correlation_id, clock.now())
        outcome = _on_capture(ctx) if kind is EventKind.CAPTURED else _on_fail(ctx, kind)
        return _finish(ctx, outcome)


def _decide_without_state(
    receipt: WebhookReceipt,
    kind: EventKind,
    skip_locked: bool,
    actor: Account | None,
    correlation_id: uuid.UUID,
) -> ProcessResult | None:
    """An attempt-level failure, a refund, a dispute or another event moves no payment: only the receipt is
    decided (it needs no target lock, so it can never wait behind one)."""
    locked = locking.lock_receipt(receipt.pk, skip_locked=skip_locked)
    if locked is None:
        return None
    if locked.outcome != ReceiptOutcome.RECEIVED:
        return ProcessResult(locked.outcome, None)
    outcome = {
        EventKind.ATTEMPT_FAILED: ReceiptOutcome.ATTEMPT_FAILED,
        EventKind.REFUNDED: ReceiptOutcome.REFUNDED,
        EventKind.DISPUTED: ReceiptOutcome.DISPUTED,
    }.get(kind, ReceiptOutcome.IGNORED)
    payment = Payment.objects.get(pk=locked.payment_id)
    _decide_receipt(locked, outcome, payment, actor, correlation_id)
    return ProcessResult(outcome, payment.state)


def _decide_receipt(
    receipt: WebhookReceipt,
    outcome: ReceiptOutcome,
    payment: Payment | None,
    actor: Account | None,
    correlation_id: uuid.UUID,
) -> None:
    """Final outcome, once. An UNMATCHED or IGNORED receipt drops its raw payload and keeps the hash and ids
    (review M-3). A decision other than APPLIED is audited (`payments.receipt_decided`)."""
    changes: dict = {"outcome": str(outcome), "processed_at": Now()}
    if outcome in BODYLESS_OUTCOMES:
        changes["raw_body"] = None
    WebhookReceipt.objects.filter(pk=receipt.pk, outcome=ReceiptOutcome.RECEIVED).update(**changes)
    if outcome is ReceiptOutcome.APPLIED:
        return
    audit.record(
        AuditAction.PAYMENT_RECEIPT_DECIDED,
        actor=actor if actor is not None else audit.SYSTEM,
        correlation_id=correlation_id,
        participant=payment.payer if payment is not None else None,
        target=("payment", payment.ref) if payment is not None else None,
        metadata={
            "provider": receipt.provider,
            "event_key": receipt.event_key,
            "event_kind": receipt.event_kind,
            "outcome": str(outcome),
            "source": receipt.source,
        },
    )


def _finish(ctx: _Context, outcome: ReceiptOutcome) -> ProcessResult:
    current = Payment.objects.get(pk=ctx.payment.pk)
    _decide_receipt(ctx.receipt, outcome, current, ctx.actor, ctx.correlation_id)
    return ProcessResult(outcome, current.state)


# --- the decisions -------------------------------------------------------------------------------------


def _terminal(payment: Payment) -> bool:
    return State(payment.state) not in (State.INITIATED, State.PENDING)


def _mismatched_order(ctx: _Context) -> bool:
    payment, receipt = ctx.payment, ctx.receipt
    if receipt.payment_ref and receipt.payment_ref != payment.ref:
        return True
    if payment.gateway_order_id and receipt.gateway_order_id != payment.gateway_order_id:
        return True
    if (
        receipt.gateway_order_id and not payment.gateway_order_id
    ):  # the order must not belong to another payment
        return (
            Payment.objects.filter(provider=payment.provider, gateway_order_id=receipt.gateway_order_id)
            .exclude(pk=payment.pk)
            .exists()
        )
    return False


def _amount_matches(ctx: _Context) -> bool:
    payment, receipt = ctx.payment, ctx.receipt
    return receipt.amount_paise == payment.amount_paise and receipt.currency == payment.currency


def _captured_as_charged(ctx: _Context) -> bool:
    return not _mismatched_order(ctx) and _amount_matches(ctx)


def _report_late_capture(
    handler: Payable, lock: TargetLock, payment: Payment, correlation_id: uuid.UUID
) -> None:
    notify = getattr(handler, "on_late_capture", None)  # optional on the seam
    if notify is not None:
        notify(lock=lock, payment=state.payment_view(payment, correlation_id=correlation_id))


def report_late_capture(*, payment_ref: str, correlation_id: uuid.UUID) -> None:
    """For a capture that only reconciliation saw (no webhook, and an ended payment is never applied): tell
    the payable, under the usual locks, in its own transaction. No payment or receipt is written."""

    def once() -> None:
        with transaction.atomic(), local_timeouts(lock=LOCK_TIMEOUT_SECONDS):
            plain = Payment.objects.filter(ref=payment_ref).first()
            if plain is None or not _ended_unpaid(plain):
                return
            handler = registry.get(plain.target_type)
            if getattr(handler, "on_late_capture", None) is None:
                return
            lock = handler.acquire(
                target_id=plain.target_id, purpose=Purpose.CONFIRM, actor_id=None, skip_locked=False
            )
            if lock is None:
                raise PayableMisuse("The payment's target does not exist.")
            locking.require_live(lock, target_type=plain.target_type, target_id=plain.target_id)
            payment = locking.lock_payment(plain.pk, skip_locked=False)
            if payment is not None and _ended_unpaid(payment):
                _report_late_capture(handler, lock, payment, correlation_id)

    retry_on_conflict(once)


def _ended_unpaid(payment: Payment) -> bool:
    return _terminal(payment) and payment.state != State.SUCCESS


def _on_capture(ctx: _Context) -> ReceiptOutcome:
    payment, receipt = ctx.payment, ctx.receipt
    if payment.state == State.SUCCESS:  # classified before any UPDATE (review H-2)
        same = receipt.gateway_payment_id == payment.gateway_payment_id
        return ReceiptOutcome.DUPLICATE if same else ReceiptOutcome.DUPLICATE_CAPTURE
    if (
        Payment.objects.filter(gateway_payment_id=receipt.gateway_payment_id).exclude(pk=payment.pk).exists()
    ):  # FR-DATA-4: one gateway payment, one payment
        return ReceiptOutcome.DUPLICATE_CAPTURE
    if _terminal(payment):
        if _captured_as_charged(ctx):
            _report_late_capture(ctx.handler, ctx.lock, payment, ctx.correlation_id)
        return ReceiptOutcome.LATE_CAPTURE  # OQ-P2 (a): the payment stays terminal, never applied
    if _mismatched_order(ctx):
        return ReceiptOutcome.ORDER_MISMATCH  # review H-3: listed, never applied
    if not _amount_matches(ctx):
        return ReceiptOutcome.AMOUNT_MISMATCH  # PY-8
    # A webhook capture is judged on when its signed notice was received (owner decision 16), not on when it
    # is processed. An Admin-applied missed capture (OQ-P1 (a)) is judged on the gateway's own capture time,
    # so a capture made in time but never delivered can still be applied while the payment is open.
    noticed = notices.received_at(payment, receipt)
    if noticed is not None:
        late = noticed > payment.expires_at
    else:
        late = (receipt.signed_at or ctx.now) >= payment.expires_at
    if late:
        if not notices.capture_waiting(payment):  # an on-time notice still waits: leave the payment to it
            _expire_first(ctx)
            expired = Payment.objects.get(pk=payment.pk)
            _report_late_capture(ctx.handler, ctx.lock, expired, ctx.correlation_id)
        return ReceiptOutcome.LATE_CAPTURE
    _apply_success(ctx, noticed)
    return ReceiptOutcome.APPLIED


def _on_fail(ctx: _Context, kind: EventKind) -> ReceiptOutcome:
    payment, receipt = ctx.payment, ctx.receipt
    target = State.FAILED if kind is EventKind.ORDER_FAILED else State.CANCELLED
    if payment.state == target:
        return ReceiptOutcome.DUPLICATE
    if _terminal(payment):
        return ReceiptOutcome.IGNORED
    if _mismatched_order(ctx):
        return ReceiptOutcome.ORDER_MISMATCH
    if ctx.now >= payment.expires_at:
        if not notices.capture_waiting(payment):
            _expire_first(ctx)
        return ReceiptOutcome.IGNORED
    if payment.state == State.INITIATED and not receipt.gateway_order_id:
        return ReceiptOutcome.IGNORED  # nothing ties the event to a recorded order
    payment = _record_order_if_needed(ctx)
    reason = Reason.GATEWAY_FAILED if target is State.FAILED else Reason.GATEWAY_CANCELLED
    before = payment.state
    moved = state.move(
        payment,
        target,
        source=ctx.source,
        reason=reason.value,
        receipt_id=receipt.pk,
        actor_id=ctx.actor.pk if ctx.actor else None,
        correlation_id=ctx.correlation_id,
        fields={"terminal_reason": reason.value},
    )
    ctx.handler.on_failure(
        lock=ctx.lock, payment=state.payment_view(moved, correlation_id=ctx.correlation_id)
    )
    _audit(ctx, moved, before, reason.value)
    return ReceiptOutcome.APPLIED


def _expire_first(ctx: _Context) -> None:
    """Move an open payment past its deadline to EXPIRED and run the payable's `on_expired`, before the late
    event is recorded (H-2): the end state does not depend on whether the expiry job ran first (C-5)."""
    payment = ctx.payment
    reason = Reason.TARGET_DEADLINE if payment.deadline_source == DeadlineSource.TARGET else Reason.TIMEOUT
    before = payment.state
    moved = state.move(
        payment,
        State.EXPIRED,
        source=ctx.source,
        reason=reason.value,
        actor_id=ctx.actor.pk if ctx.actor else None,
        correlation_id=ctx.correlation_id,
        fields={"terminal_reason": reason.value},
    )
    ctx.handler.on_expired(
        lock=ctx.lock, payment=state.payment_view(moved, correlation_id=ctx.correlation_id)
    )
    _audit(ctx, moved, before, reason.value)


def _record_order_if_needed(ctx: _Context) -> Payment:
    """A capture or failure that names the order before initiation's Tx2 committed (matched by our receipt):
    INITIATED to PENDING first, then the event's own edge."""
    payment = ctx.payment
    if payment.state != State.INITIATED:
        return payment
    moved = state.move(
        payment,
        State.PENDING,
        source=ctx.source,
        reason="ORDER_RECORDED",
        actor_id=ctx.actor.pk if ctx.actor else None,
        correlation_id=ctx.correlation_id,
        fields={"gateway_order_id": ctx.receipt.gateway_order_id},
    )
    _audit(ctx, moved, State.INITIATED.value, "ORDER_RECORDED")
    return moved


def _apply_success(ctx: _Context, noticed: datetime | None) -> None:
    """PENDING to SUCCESS, history, then the payable's `on_success` (at most once, H-5)."""
    payment = _record_order_if_needed(ctx)
    receipt = ctx.receipt
    before = payment.state
    moved = state.move(
        payment,
        State.SUCCESS,
        source=ctx.source,
        reason="CAPTURED",
        receipt_id=receipt.pk,
        actor_id=ctx.actor.pk if ctx.actor else None,
        correlation_id=ctx.correlation_id,
        fields={
            "gateway_payment_id": receipt.gateway_payment_id,
            "gateway_signature": receipt.signature,
            "decided_by_receipt_id": receipt.pk,
            "applied_outcome": "APPLIED",
        },
    )
    view = state.payment_view(moved, correlation_id=ctx.correlation_id)
    result = ctx.handler.on_success(lock=ctx.lock, payment=replace(view, notice_received_at=noticed))
    if isinstance(result, NotApplied):
        Payment.objects.filter(pk=moved.pk).update(
            applied_outcome="NOT_APPLIED", applied_reason=result.reason
        )
        moved = Payment.objects.get(pk=moved.pk)
    elif not isinstance(result, Applied):
        raise PayableMisuse("on_success must return Applied or NotApplied.")
    _audit(ctx, moved, before, "CAPTURED")


def _audit(ctx: _Context, payment: Payment, from_state: str, reason: str) -> None:
    state.audit_change(
        payment,
        from_state=from_state,
        source=ctx.source,
        reason=reason,
        actor=ctx.actor,
        correlation_id=ctx.correlation_id,
    )
    if ctx.source is Source.RECONCILIATION:
        logger.info("Payment %s moved by an Admin's reconciliation.", payment.ref)
