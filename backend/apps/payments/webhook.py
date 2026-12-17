"""The gateway webhook, `POST /api/webhooks/payment` (plan section 6.2; FR-PAY-5, FR-PAY-6, FR-PAY-7,
FR-API-23; reviews M-1 to M-4, L-2).

Order of work, each step before the next:

1. Size cap (the view reads the stream bounded).
2. `adapter.verify()` BEFORE any parsing. A failure counts against the per-address and global rejection
   limits (keyed by `/64` for IPv6), is logged as a WARNING and audited (`payments.webhook_rejected`: the
   reason code, the byte length and the SHA-256, never the body); over a limit it is logged only, answered 429
   and not audited; an unavailable limit store answers 503 and writes no audit row (fail closed).
3. `adapter.parse()`: validated scalars; the event key comes from the signed bytes only (review M-1).
4. Tx-R: the receipt row, `INSERT ... ON CONFLICT (provider, event_key) DO NOTHING`; the payment matched by a
   plain read; an unmatched or ignorable event keeps only a hash and ids (review M-3); no audit row on a
   conflict.
5. Tx-P: `processing.process()`. A verified delivery answers 200 whatever the outcome (a duplicate included);
   a payable that is not ready, or a lock or statement timeout, answers 503 and the receipt stays RECEIVED
   (the gateway retries, and `reprocess_received` picks it up, review M-4).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass

from django.db import connection, transaction

from apps.accounts import throttles
from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.public_content import address_key

from . import clock, notices, processing
from .adapters import base as adapter_base
from .adapters.base import GatewayEvent, Rejection, Verified
from .adapters.registry import AdapterUnavailable, get_adapter
from .models import Payment, WebhookReceipt
from .payables import PayableNotReady
from .types import MAX_BODY_BYTES, EventKind, ReceiptOutcome, ReceiptSource, Source

logger = logging.getLogger("apps.payments.webhook")

REJECTED_MESSAGE = "Webhook rejected."


@dataclass(frozen=True)
class WebhookResult:
    status: int
    retry_after: int | None = None
    rejected: bool = False


def receive(
    *,
    body: bytes,
    headers,
    address: str | None,
    correlation_id: uuid.UUID | None = None,
    declared_bytes: int | None = None,
) -> WebhookResult:
    """`declared_bytes` is set when the request declared a body over the cap and the view did not read it."""
    correlation = correlation_id or uuid.uuid4()
    if declared_bytes is not None:
        return _reject(adapter_base.TOO_LARGE, body, address, correlation, declared_bytes=declared_bytes)
    try:
        adapter = get_adapter()
    except AdapterUnavailable:
        return _reject(
            adapter_base.SIGNATURE_INVALID, body, address, correlation
        )  # no adapter: nothing verifies
    if len(body) > MAX_BODY_BYTES:
        return _reject(adapter_base.TOO_LARGE, body, address, correlation)
    verdict = adapter.verify(body=body, headers=headers, now=clock.now())
    if isinstance(verdict, Rejection):
        return _reject(verdict.code, body, address, correlation)
    event = adapter.parse(verified=verdict)
    receipt_id, decided = _store_receipt(adapter.name, verdict, event, correlation)
    if not decided:
        try:
            processing.process(receipt_id=receipt_id, source=Source.WEBHOOK, correlation_id=correlation)
        except PayableNotReady:
            logger.warning("A payable is not ready for a verified payment event; the receipt stays RECEIVED.")
            return WebhookResult(503, retry_after=2)
    return WebhookResult(200)


def _reject(
    code: str,
    body: bytes,
    address: str | None,
    correlation_id: uuid.UUID,
    *,
    declared_bytes: int | None = None,
) -> WebhookResult:
    identifier = address_key(address)
    for scope in (throttles.WEBHOOK_REJECTIONS_PER_ADDRESS, throttles.WEBHOOK_REJECTIONS_GLOBAL):
        key = identifier if scope is throttles.WEBHOOK_REJECTIONS_PER_ADDRESS else "all"
        decision = throttles.AttemptLimiter(scope).consume(
            key
        )  # a store failure raises 503 before any audit row
        if not decision.allowed:
            logger.warning(
                "Payment webhook rejected (%s); the rejection limit is reached, not audited.", code
            )
            decision.enforce()
    logger.warning("Payment webhook rejected (%s).", code)
    audit.record(
        AuditAction.PAYMENT_WEBHOOK_REJECTED,
        actor=audit.SYSTEM,
        correlation_id=correlation_id,
        source_address=address,
        metadata={
            "reason_code": code,
            "body_bytes": declared_bytes if declared_bytes is not None else len(body),
            "body_sha256": None if declared_bytes is not None else hashlib.sha256(body).hexdigest(),
        },
    )
    return WebhookResult(400, rejected=True)


def _match(provider: str, event: GatewayEvent) -> tuple[int, int, str] | None:
    """The payment an event belongs to (plain read): by the gateway order id, else by our `PY-` receipt."""
    if event.gateway_order_id:
        row = (
            Payment.objects.filter(provider=provider, gateway_order_id=event.gateway_order_id)
            .values_list("id", "payer_id", "ref")
            .first()
        )
        if row is not None:
            return row
    if event.payment_ref:
        return (
            Payment.objects.filter(provider=provider, ref=event.payment_ref)
            .values_list("id", "payer_id", "ref")
            .first()
        )
    return None


_INSERT = """
INSERT INTO payments_webhookreceipt
    (provider, event_key, event_kind, gateway_order_id, gateway_payment_id, payment_ref, amount_paise,
     currency,
     payment_id, raw_body, body_sha256, body_bytes, signature, signed_at, source, outcome, received_at,
     processed_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
        COALESCE(%s, statement_timestamp()),
        CASE WHEN %s = 'RECEIVED' THEN NULL ELSE statement_timestamp() END)
ON CONFLICT (provider, event_key) DO NOTHING
RETURNING id
"""


def after_notice_stored() -> None:
    """After the receipt's insert, before Tx-R commits. A no-op; race tests replace it to pause a delivery."""


def _store_receipt(
    provider: str, verified: Verified, event: GatewayEvent, correlation_id: uuid.UUID
) -> tuple[int, bool]:
    """Tx-R. Returns (receipt id, whether it is already decided)."""
    with transaction.atomic():
        matched = _match(provider, event)
        if matched is None:
            outcome = ReceiptOutcome.UNMATCHED
        elif event.kind is EventKind.OTHER:
            outcome = ReceiptOutcome.IGNORED
        else:
            outcome = ReceiptOutcome.RECEIVED
        keep_body = outcome is ReceiptOutcome.RECEIVED
        body = verified.body
        received_at = None  # the database's own statement time
        if keep_body and event.kind is EventKind.CAPTURED:
            notices.hold_off_expiry(matched[0])
            # The deadline clock (owner decision 16), read after the hold so no expiry can run in between.
            received_at = clock.now()
        with connection.cursor() as cursor:
            cursor.execute(
                _INSERT,
                [
                    provider,
                    event.event_key,
                    event.kind.value,
                    event.gateway_order_id,
                    event.gateway_payment_id,
                    event.payment_ref,
                    event.amount_paise,
                    event.currency,
                    matched[0] if matched else None,
                    body if keep_body else None,
                    hashlib.sha256(body).hexdigest(),
                    len(body),
                    verified.signature,
                    verified.signed_at,
                    ReceiptSource.WEBHOOK.value,
                    outcome.value,
                    received_at,
                    outcome.value,
                ],
            )
            inserted = cursor.fetchone()
        after_notice_stored()
        if inserted is None:  # a delivery we already hold: no audit row (review M-1)
            existing = WebhookReceipt.objects.get(provider=provider, event_key=event.event_key)
            return existing.pk, existing.outcome != ReceiptOutcome.RECEIVED
        audit.record(
            AuditAction.PAYMENT_WEBHOOK_RECEIVED,
            actor=audit.SYSTEM,
            correlation_id=correlation_id,
            participant=Account.objects.get(pk=matched[1]) if matched else None,
            target=("payment", matched[2]) if matched else None,
            metadata={
                "provider": provider,
                "event_kind": event.kind.value,
                "event_key": event.event_key,
                "outcome": outcome.value,
                "verified": True,
            },
        )
        return inserted[0], outcome is not ReceiptOutcome.RECEIVED
