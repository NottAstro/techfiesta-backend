"""Reconciliation data and the Admin-applied missed capture (plan section 6.4; PY-12; FR-PAY-10, FR-ANL-16,
FR-ANL-17; owner decisions SD-120: OQ-P1 (a), OQ-P2 (a)).

`compare()` reads the gateway FIRST, then one local snapshot, then fetches each candidate again and compares
it with a fresh plain read, so a webhook that commits in between never produces a false item (race 5). It
returns classified items (refs and ids only); the Admin route and report are 4.14b's.

`apply_missed()` is a SERVICE, no route: a capture whose webhook was missed is applied only when an Admin
applies it, with a reason, through the same `processing.process()` path (source RECONCILIATION), the fetched
gateway record stored as the receipt's evidence, audited, never automatic. It applies to a payment that is
still INITIATED or PENDING; a payment that already ended stays terminal and its capture is LATE_CAPTURE
(OQ-P2 (a)), listed here, never applied.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import connection, transaction
from django.db.models import Q

from apps.accounts.models import Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode

from . import clock, processing
from .adapters.base import GatewayPayment
from .adapters.registry import get_adapter
from .models import Payment, WebhookReceipt
from .types import MAX_BODY_BYTES, EventKind, ReceiptOutcome, ReceiptSource, Source, State

logger = logging.getLogger(__name__)

PAGE = 500
MAX_REFETCH = 200
UNPROCESSED_AFTER = timedelta(minutes=10)

# Item classes (FR-ANL-16, plus the 4.5 reviews' H-2, H-3, M-6)
SYSTEM_ONLY = "SYSTEM_ONLY"  # we record SUCCESS, the gateway does not confirm it
GATEWAY_ONLY = (
    "GATEWAY_ONLY"  # the gateway captured, we never applied it (a missed webhook, or a late capture)
)
AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
STUCK_PENDING = "STUCK_PENDING"
DUPLICATE_CAPTURE = "DUPLICATE_CAPTURE"
UNPROCESSED_RECEIPT = "UNPROCESSED_RECEIPT"
LATE_CAPTURE = "LATE_CAPTURE"
ORDER_MISMATCH = "ORDER_MISMATCH"
SUCCESS_NOT_APPLIED = "SUCCESS_NOT_APPLIED"  # the money moved, the payable refused to confirm (NotApplied)
REFUNDED = "REFUNDED"
DISPUTED = "DISPUTED"
CLASSES = (
    SYSTEM_ONLY,
    GATEWAY_ONLY,
    AMOUNT_MISMATCH,
    STUCK_PENDING,
    DUPLICATE_CAPTURE,
    UNPROCESSED_RECEIPT,
    LATE_CAPTURE,
    ORDER_MISMATCH,
    SUCCESS_NOT_APPLIED,
    REFUNDED,
    DISPUTED,
)
_RECEIPT_CLASS = {
    ReceiptOutcome.LATE_CAPTURE: LATE_CAPTURE,
    ReceiptOutcome.DUPLICATE_CAPTURE: DUPLICATE_CAPTURE,
    ReceiptOutcome.ORDER_MISMATCH: ORDER_MISMATCH,
    ReceiptOutcome.AMOUNT_MISMATCH: AMOUNT_MISMATCH,
    ReceiptOutcome.REFUNDED: REFUNDED,
    ReceiptOutcome.DISPUTED: DISPUTED,
}


@dataclass(frozen=True)
class Item:
    klass: str
    payment_ref: str | None
    gateway_order_id: str | None = None
    gateway_payment_id: str | None = None
    system_amount_paise: int | None = None
    gateway_amount_paise: int | None = None


@dataclass(frozen=True)
class Comparison:
    """The items, and whether the re-fetch cap was reached (candidates past the 200th are not checked)."""

    items: list[Item]
    refetch_capped: bool


def compare(*, flow: str, since: datetime, until: datetime) -> list[Item]:
    return compare_with_cap(flow=flow, since=since, until=until).items


def compare_with_cap(*, flow: str, since: datetime, until: datetime) -> Comparison:
    adapter = get_adapter()
    gateway = adapter.list_payments(since=since, until=until)  # (1) the gateway first
    with read_snapshot():  # (2) one local snapshot
        payments = _payments(flow, since, until)
        receipts = _receipts(flow, since, until)
        # 4.14b1 review H-2: the gateway lists captures of EVERY flow. One query names the ones that belong to
        # another flow, so they are neither items of this flow nor re-fetches against the cap.
        foreign = _foreign_captures(flow, gateway)
    items: list[Item] = []
    by_order = {p.gateway_order_id: p for p in payments if p.gateway_order_id}
    by_ref = {p.ref: p for p in payments}
    seen_orders: set[str] = set()
    candidates: list[tuple[str, GatewayPayment | Payment]] = []
    for captured in gateway:
        if (captured.gateway_order_id, captured.payment_ref) in foreign:
            continue  # another flow's payment: not this flow's discrepancy
        seen_orders.add(captured.gateway_order_id)
        local = by_order.get(captured.gateway_order_id) or by_ref.get(captured.payment_ref or "")
        if local is None:
            candidates.append((GATEWAY_ONLY, captured))
            continue
        if local.state == State.SUCCESS:
            if local.gateway_payment_id != captured.gateway_payment_id:
                items.append(_item(DUPLICATE_CAPTURE, local, captured))
            elif local.amount_paise != captured.amount_paise:
                items.append(_item(AMOUNT_MISMATCH, local, captured))
        else:
            candidates.append((GATEWAY_ONLY, captured))
    for local in payments:
        if local.state == State.SUCCESS and local.gateway_order_id not in seen_orders:
            candidates.append((SYSTEM_ONLY, local))
    now = clock.now()
    for local in payments:
        if local.state == State.SUCCESS and local.applied_outcome == "NOT_APPLIED":
            items.append(_item(SUCCESS_NOT_APPLIED, local, None))
        if local.state == State.PENDING and local.expires_at <= now:
            items.append(_item(STUCK_PENDING, local, None))
    for receipt, payment_ref in receipts:  # the gateway-side outcomes that moved nothing
        klass = _RECEIPT_CLASS.get(ReceiptOutcome(receipt.outcome))
        if klass is not None:
            items.append(
                Item(
                    klass,
                    payment_ref,
                    receipt.gateway_order_id,
                    receipt.gateway_payment_id,
                    None,
                    receipt.amount_paise,
                )
            )
        elif receipt.outcome == ReceiptOutcome.RECEIVED and receipt.received_at <= now - UNPROCESSED_AFTER:
            items.append(
                Item(UNPROCESSED_RECEIPT, payment_ref, receipt.gateway_order_id, receipt.gateway_payment_id)
            )
    for klass, subject in candidates[:MAX_REFETCH]:  # (3) fetch again, compare with a fresh read
        resolved = _recheck(adapter, klass, subject, flow)
        if resolved is not None:
            items.append(resolved)
    return Comparison(items, len(candidates) > MAX_REFETCH)


def _foreign_captures(flow: str, gateway: list[GatewayPayment]) -> set[tuple[str, str | None]]:
    """(gateway order id, our receipt ref) of the gateway captures that belong to another flow: its order id
    belongs to a payment of another flow, or it matches no payment and its receipt ref names a payment of
    another flow. An order id that is this flow's wins over a receipt ref that names another."""
    orders = [c.gateway_order_id for c in gateway]
    refs = [c.payment_ref for c in gateway if c.payment_ref]
    if not orders:
        return set()
    known = Payment.objects.filter(Q(gateway_order_id__in=orders) | Q(ref__in=refs))
    flow_of_order = {p.gateway_order_id: p.flow for p in known if p.gateway_order_id in orders}
    flow_of_ref = {p.ref: p.flow for p in known}
    foreign: set[tuple[str, str | None]] = set()
    for capture in gateway:
        order_flow = flow_of_order.get(capture.gateway_order_id)
        if order_flow is not None:
            if order_flow != flow:
                foreign.add((capture.gateway_order_id, capture.payment_ref))
        elif capture.payment_ref in flow_of_ref and flow_of_ref[capture.payment_ref] != flow:
            foreign.add((capture.gateway_order_id, capture.payment_ref))
    return foreign


def _item(klass: str, local: Payment, captured: GatewayPayment | None) -> Item:
    return Item(
        klass,
        local.ref,
        local.gateway_order_id,
        captured.gateway_payment_id if captured else local.gateway_payment_id,
        local.amount_paise,
        captured.amount_paise if captured else None,
    )


def _payments(flow: str, since: datetime, until: datetime) -> list[Payment]:
    rows: list[Payment] = []
    last = 0
    while True:
        page = list(
            Payment.objects.filter(
                flow=flow, id__gt=last, created_at__lte=until, state_changed_at__gte=since
            ).order_by("id")[:PAGE]
        )
        if not page:
            return rows
        rows.extend(page)
        last = page[-1].pk


def _receipts(flow: str, since: datetime, until: datetime) -> list[tuple[WebhookReceipt, str | None]]:
    rows: list[tuple[WebhookReceipt, str | None]] = []
    last = 0
    while True:
        page = list(
            WebhookReceipt.objects.filter(
                # an undecided receipt is listed however old it is: nothing else may ever bring it up again
                Q(received_at__gte=since) | Q(outcome=ReceiptOutcome.RECEIVED),
                payment__flow=flow,
                id__gt=last,
                received_at__lte=until,
            )
            .select_related("payment")
            .order_by("id")[:PAGE]
        )
        if not page:
            return rows
        rows.extend((r, r.payment.ref if r.payment else None) for r in page)
        last = page[-1].pk


def _recheck(adapter, klass: str, subject: GatewayPayment | Payment, flow: str) -> Item | None:
    """A candidate is fetched again and set against a fresh plain read; it stays an item only if both
    agree."""
    if klass == GATEWAY_ONLY:
        captured = adapter.fetch_order(gateway_order_id=subject.gateway_order_id)
        if captured is None:
            return None
        local = (
            Payment.objects.filter(gateway_order_id=captured.gateway_order_id).first()
            or Payment.objects.filter(ref=captured.payment_ref or "").first()
        )
        if local is not None and local.flow != flow:
            return None  # another flow's payment (review H-2): never leak its ref here
        if (
            local is not None
            and local.state == State.SUCCESS
            and local.gateway_payment_id == captured.gateway_payment_id
        ):
            return None  # a webhook committed meanwhile
        return Item(
            GATEWAY_ONLY,
            local.ref if local else None,
            captured.gateway_order_id,
            captured.gateway_payment_id,
            local.amount_paise if local else None,
            captured.amount_paise,
        )
    fresh = Payment.objects.get(pk=subject.pk)
    captured = (
        adapter.fetch_order(gateway_order_id=fresh.gateway_order_id) if fresh.gateway_order_id else None
    )
    if captured is not None or fresh.state != State.SUCCESS:
        return None  # the gateway does confirm it after all, or it is no longer SUCCESS
    return _item(SYSTEM_ONLY, fresh, None)


# --- the Admin-applied missed capture (OQ-P1 (a)) ------------------------------------------------------


def apply_missed(
    *, payment_ref: str, actor_id: int, correlation_id: uuid.UUID, reason: str
) -> processing.ProcessResult:
    """An Admin applies a capture whose webhook was missed. Fetches the gateway's record (network, outside any
    transaction), stores it as a RECONCILIATION receipt and runs the same Tx-P with the Admin as actor, then
    audits `payments.reconciliation_applied` with the reason. Only for a payment that is still INITIATED
    or PENDING; the capture's own time decides whether it was in time (a late one is LATE_CAPTURE, not
    applied)."""
    admin = current_actor(actor_id, roles={Role.ADMIN})
    if not isinstance(reason, str) or not reason.strip():
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, "A reason is required.", status=400, errors={"reason": "Required."}
        )
    payment = Payment.objects.filter(ref=payment_ref).first()
    if payment is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.", status=404)
    if payment.state not in (State.INITIATED, State.PENDING) or not payment.gateway_order_id:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "Only an open payment with a gateway order can be applied.",
            status=409,
            errors={"payment": "Not open."},
        )
    adapter = get_adapter()
    if adapter.name != payment.provider:  # another gateway knows nothing of this order: never ask it
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "This payment was not made through the configured gateway.",
            status=409,
            errors={"payment": "Another gateway."},
        )
    captured = adapter.fetch_order(gateway_order_id=payment.gateway_order_id)  # network, no transaction
    if captured is None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The gateway reports no capture for this payment.",
            status=409,
            errors={"payment": "No capture."},
        )

    def attempt() -> processing.ProcessResult:
        # Security review L-1: the receipt, the capture and the audit row that holds the Admin's reason commit
        # together or not at all (nothing is left for the reprocessing job to apply without a reason).
        with transaction.atomic():
            receipt_id = _store_reconciliation_receipt(payment, captured)
            result = processing.process(
                receipt_id=receipt_id,
                source=Source.RECONCILIATION,
                actor_id=admin.pk,
                correlation_id=correlation_id,
            )
            audit.record(
                AuditAction.PAYMENT_RECONCILIATION_APPLIED,
                actor=admin,
                correlation_id=correlation_id,
                participant=payment.payer,
                target=("payment", payment.ref),
                reason=reason,
                metadata={
                    "payment": payment.ref,
                    "gateway_payment_id": captured.gateway_payment_id,
                    "outcome": result.outcome if result else None,
                },
            )
        return result

    return retry_on_conflict(attempt)


def _store_reconciliation_receipt(payment: Payment, captured: GatewayPayment) -> int:
    raw = captured.raw[:MAX_BODY_BYTES]
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO payments_webhookreceipt
                (provider, event_key, event_kind, gateway_order_id, gateway_payment_id, payment_ref,
                 amount_paise, currency, payment_id, raw_body, body_sha256, body_bytes, signature, signed_at,
                 source, outcome, processed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, %s, %s, 'RECEIVED', NULL)
            ON CONFLICT (provider, event_key) DO NOTHING
            RETURNING id
            """,
            [
                payment.provider,
                f"recon:{captured.gateway_payment_id}",
                EventKind.CAPTURED.value,
                captured.gateway_order_id,
                captured.gateway_payment_id,
                captured.payment_ref,
                captured.amount_paise,
                captured.currency,
                payment.pk,
                raw,
                hashlib.sha256(raw).hexdigest(),
                len(raw),
                captured.captured_at,
                ReceiptSource.RECONCILIATION.value,
            ],
        )
        row = cursor.fetchone()
    if row is not None:
        return row[0]
    return WebhookReceipt.objects.get(
        provider=payment.provider, event_key=f"recon:{captured.gateway_payment_id}"
    ).pk
