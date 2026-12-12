"""The expiry job (TU-16; FR-PAY-11; adoption H-1): close the top-ups past their window, and every
top-up still awaiting payment once the coin expiry has passed, so a later capture is a late one and
falls under SD-120 B3.

Each candidate runs in its own `engine.run()`: `acquire(CLOSE, skip_locked)` then a re-check under the lock,
then `close_open(to_state=EXPIRED, reason=TARGET_EXPIRED, skip_locked=True)`. If `succeeded` is set: log an
ERROR, roll back and skip. If a payment is busy: skip. Otherwise the top-up closes `EXPIRED` (its own window)
or `SPENDING_CLOSED` (the coin expiry). The job never waits; errors are isolated per top-up. This is the
adopted 4.6a pattern word for word (adoption section 2, "4.6a expiry").
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field

from django.db import transaction

from apps.ledger import clock, engine
from apps.payments import api
from apps.payments.payables import PaymentBusy, Purpose

from . import closing, locking, selectors
from .constants import EXPIRE_BATCH, CloseReason, State
from .models import TopUp
from .payable import TopupPayable

logger = logging.getLogger(__name__)


@dataclass
class Report:
    done: int = 0
    skipped: int = 0
    errors: int = 0
    refs: list[str] = field(default_factory=list)


class _Skip(Exception):
    """Roll the candidate's transaction back and skip it, with the reason."""

    def __init__(self, outcome: str) -> None:
        super().__init__(outcome)
        self.outcome = outcome


def expire_due(*, limit: int = EXPIRE_BATCH) -> Report:
    """Close up to `limit` candidates; a plain read, ordered by `(expires_at, id)`."""
    report = Report()
    instant = clock.posting_instant()
    stamp = selectors.settings_stamp()
    awaiting = TopUp.objects.filter(state=State.AWAITING_PAYMENT.value)
    if stamp.coin_expiry_at is None or stamp.coin_expiry_at > instant:
        awaiting = awaiting.filter(expires_at__lte=instant)
    candidates = list(awaiting.order_by("expires_at", "id").values_list("pk", "ref")[:limit])
    for topup_id, ref in candidates:
        try:
            outcome = engine.run(lambda topup_id=topup_id: _expire_once(topup_id))
        except Exception as failure:  # noqa: BLE001  (per-top-up isolation)
            report.errors += 1
            report.refs.append(ref)
            logger.error(
                "Expiring top-up %s failed (%s); it stays open for the next run.", ref, type(failure).__name__
            )
            continue
        if outcome == "expired":
            report.done += 1
        else:
            report.skipped += 1
    return report


def _expire_once(topup_id: int) -> str:
    try:
        with transaction.atomic():
            return _expire_locked(topup_id)
    except _Skip as skip:
        return skip.outcome


def _expire_locked(topup_id: int) -> str:
    lock = TopupPayable().acquire(target_id=topup_id, purpose=Purpose.CLOSE, actor_id=None, skip_locked=True)
    if lock is None:
        return "busy"
    instant = locking.session_for(lock).instant
    topup = TopUp.objects.get(pk=topup_id)  # re-read under the lock
    if topup.state != State.AWAITING_PAYMENT:
        return "gone"
    stamp = selectors.settings_stamp()
    lapsed = instant >= topup.expires_at
    cut_off = stamp.coin_expiry_at is not None and instant >= stamp.coin_expiry_at
    if not (lapsed or cut_off):
        return "gone"
    correlation_id = uuid.uuid4()
    try:
        closed = api.close_open(
            lock=lock,
            to_state="EXPIRED",
            reason="TARGET_EXPIRED",
            actor_id=None,
            correlation_id=correlation_id,
            skip_locked=True,
        )
    except PaymentBusy:
        raise _Skip("busy") from None
    if closed.succeeded is not None:
        logger.error(
            "Top-up %s is awaiting payment but payment %s succeeded; not expired (reconcile it).",
            topup.ref,
            closed.succeeded.ref,
        )
        raise _Skip("success")
    last = closed.closed[0].ref if closed.closed else ""
    closing.close_unfulfilled(
        topup=topup,
        reason=CloseReason.EXPIRED if lapsed else CloseReason.SPENDING_CLOSED,
        payment_ref=last,
        correlation_id=correlation_id,
    )
    return "expired"
