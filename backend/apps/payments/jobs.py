"""The scheduled jobs (plan section 6.4, PY-11; review M-4): `expire_due` and `reprocess_received`.

Both never wait: every lock is `SKIP LOCKED`, a busy item is left for the next run (60 s later), and each item
runs in its own transaction so one failure never blocks the rest (the 4.15a pattern). Errors are counted and
logged by `PY-` ref only. A payment whose target type has no registered payable is skipped (fail closed).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import timedelta

from django.db import transaction

from apps.core.db.retry import retry_on_conflict

from . import clock, locking, notices, processing, registry, state
from .models import Payment, WebhookReceipt
from .payables import PayableNotReady, Purpose
from .types import OPEN_STATES, DeadlineSource, Reason, ReceiptOutcome, Source, State

logger = logging.getLogger(__name__)

BATCH = 500
REPROCESS_AFTER = timedelta(
    seconds=30
)  # a RECEIVED receipt younger than this is probably still being handled


@dataclass
class JobReport:
    done: int = 0
    skipped: int = 0
    errors: int = 0
    refs: list[str] = field(default_factory=list)  # `PY-` refs (or receipt ids) that failed


def expire_due(*, limit: int = BATCH) -> JobReport:
    """FR-PAY-11: INITIATED and PENDING payments past `expires_at` become EXPIRED, the payable's `on_expired`
    runs once, and the target stays unconfirmed."""
    report = JobReport()
    candidates = list(
        Payment.objects.filter(
            state__in=[s.value for s in OPEN_STATES],
            expires_at__lte=clock.now(),
            target_type__in=registry.registered(),
        )
        .order_by("expires_at", "id")
        .values_list("id", "ref")[:limit]
    )
    for payment_id, ref in candidates:
        try:
            outcome = retry_on_conflict(lambda payment_id=payment_id: _expire_once(payment_id))
        except PayableNotReady:
            report.skipped += 1
            logger.info("Payment %s: its payable is not ready to expire it; skipped.", ref)
            continue
        except Exception as failure:  # noqa: BLE001  (per-payment isolation)
            report.errors += 1
            report.refs.append(ref)
            logger.error(
                "Expiring payment %s failed (%s); it stays open for the next run.",
                ref,
                type(failure).__name__,
            )
            continue
        if outcome == "expired":
            report.done += 1
        else:
            report.skipped += 1
    return report


def _expire_once(payment_id: int) -> str:
    with transaction.atomic():
        plain = Payment.objects.filter(pk=payment_id).first()
        if plain is None or plain.state not in {s.value for s in OPEN_STATES}:
            return "gone"
        handler = registry.get(plain.target_type)
        if handler is None:
            logger.warning(
                "Payment %s: no payable is registered for %s; skipped.", plain.ref, plain.target_type
            )
            return "no_handler"
        lock = handler.acquire(
            target_id=plain.target_id, purpose=Purpose.EXPIRE, actor_id=None, skip_locked=True
        )
        if lock is None:
            return "busy"
        locking.require_live(lock, target_type=plain.target_type, target_id=plain.target_id)
        locking.require_purpose(lock, Purpose.EXPIRE)
        payment = locking.lock_payment(payment_id, skip_locked=True)
        if payment is None:
            return "busy"
        # Re-checked under the locks: a webhook, Tx2 or close_open may have moved it since the plain read.
        if payment.state not in {s.value for s in OPEN_STATES} or payment.expires_at > clock.now():
            return "gone"
        if notices.capture_waiting(payment):  # owner decision 16: the on-time notice decides it
            return "busy"
        reason = (
            Reason.TARGET_DEADLINE if payment.deadline_source == DeadlineSource.TARGET else Reason.TIMEOUT
        )
        before = payment.state
        correlation = uuid.uuid4()
        moved = state.move(
            payment,
            State.EXPIRED,
            source=Source.EXPIRY_JOB,
            reason=reason.value,
            correlation_id=correlation,
            fields={"terminal_reason": reason.value},
        )
        handler.on_expired(lock=lock, payment=state.payment_view(moved, correlation_id=correlation))
        state.audit_change(
            moved,
            from_state=before,
            source=Source.EXPIRY_JOB,
            reason=reason.value,
            actor=None,
            correlation_id=correlation,
        )
        return "expired"


def reprocess_received(*, limit: int = BATCH) -> JobReport:
    """Review M-4: a verified receipt stuck in RECEIVED (a lock timeout, a payable that was not ready, a
    crash) is decided here without waiting for the gateway to retry. Never waits (`SKIP LOCKED`)."""
    report = JobReport()
    cutoff = clock.now() - REPROCESS_AFTER
    candidates = list(
        WebhookReceipt.objects.filter(
            outcome=ReceiptOutcome.RECEIVED,
            received_at__lte=cutoff,
            payment__target_type__in=registry.registered(),
        )
        .order_by("received_at", "id")
        .values_list("id", flat=True)[:limit]
    )
    for receipt_id in candidates:
        try:
            result = processing.process(receipt_id=receipt_id, source=Source.WEBHOOK, skip_locked=True)
        except PayableNotReady:
            report.skipped += 1
            continue
        except Exception as failure:  # noqa: BLE001  (per-receipt isolation)
            report.errors += 1
            report.refs.append(str(receipt_id))
            logger.error("Reprocessing receipt %s failed (%s).", receipt_id, type(failure).__name__)
            continue
        if result is None:
            report.skipped += 1
        else:
            report.done += 1
    return report
