"""Owner decision 16 (17 December 2026): a signature-verified capture notice RECEIVED on or before the payment
deadline is on time, even if it is processed later. Plain reads of the stored webhook receipts (their
`received_at` is immutable); an Admin's reconciliation receipt is never a notice.

While an on-time notice is still RECEIVED, nothing may expire its payment: the expiry job, the targets' own
expiry (`api.close_open` to EXPIRED) and a later event's expire-first all ask `capture_waiting`.

A notice being stored right now is not yet visible to them, so the webhook holds a per-payment advisory lock
(shared) until its receipt commits, and `capture_waiting` only TRIES it (exclusive): refused means a notice is
in flight, so the expiry leaves the payment for the next run; granted means any later notice waits until the
expiry has committed and is received after it. No row lock is taken before the target's (S-3), and nothing
that holds another lock ever waits for this one.

The deferral is bounded. A notice still undecided `GIVE_UP_AFTER` past the deadline (processing that fails
every time) stops holding the payment, which then expires like any other. Its receipt is never discarded: it
stays RECEIVED, listed by reconciliation as UNPROCESSED_RECEIPT for an Admin to follow up, and as LATE_CAPTURE
if it is ever decided after the expiry."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db import connection
from django.db.models import Min

from . import clock
from .models import Payment, WebhookReceipt
from .types import EventKind, ReceiptOutcome, ReceiptSource


def _waiting(payment: Payment):
    return WebhookReceipt.objects.filter(
        payment_id=payment.pk,
        source=ReceiptSource.WEBHOOK.value,
        event_kind=EventKind.CAPTURED.value,
        outcome=ReceiptOutcome.RECEIVED.value,
    )


logger = logging.getLogger(__name__)

# The reprocessing job retries every minute, so this is far longer than any passing fault.
GIVE_UP_AFTER = timedelta(hours=24)

_LOCK_CLASS = 16  # the two-key advisory space of this module (owner decision 16)


def hold_off_expiry(payment_id: int) -> None:
    """The webhook's side: take it first, in the transaction that stores the notice."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock_shared(%s, %s::int)", [_LOCK_CLASS, payment_id])


def capture_waiting(payment: Payment) -> bool:
    """An on-time capture notice for this payment has not been decided yet, or a notice is being stored.
    Call it in the transaction that would expire the payment, holding the payment row."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s, %s::int)", [_LOCK_CLASS, payment.pk])
        if not cursor.fetchone()[0]:
            return True
    if not _waiting(payment).filter(received_at__lte=payment.expires_at).exists():
        return False
    if clock.now() < payment.expires_at + GIVE_UP_AFTER:
        return True
    logger.error(
        "Payment %s: an on-time capture notice is still undecided past the limit and no longer holds it "
        "open. An Admin must follow it up in reconciliation.",
        payment.ref,
    )
    return False


def received_at(payment: Payment, receipt: WebhookReceipt) -> datetime | None:
    """When the server first received the notice of this receipt's capture (another event for the same gateway
    payment counts, while it is undecided). None for a receipt that is not a webhook's."""
    if receipt.source != ReceiptSource.WEBHOOK.value:
        return None
    earlier = _waiting(payment).filter(gateway_payment_id=receipt.gateway_payment_id)
    found = earlier.aggregate(at=Min("received_at"))["at"]
    return receipt.received_at if found is None else min(found, receipt.received_at)
