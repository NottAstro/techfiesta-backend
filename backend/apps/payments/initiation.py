"""Payment initiation, `POST /api/payments/initiate` (plan section 6.3; FR-API-20b, FR-API-6, FR-PAY-1, 3e,
11; review H-3, adoption section 3).

Two transactions around one gateway call; no lock is held across the call (R6):

* **Tx1** (`retry_on_conflict`): `handler.acquire(INITIATE)` (the block's first lock) -> the payer re-read
  ACTIVE -> the idempotency record (replay, resume or conflict) -> refuse when a SUCCESS payment exists ->
  `quote` -> the open-payment check (a stale INITIATED payment with no gateway order is cancelled, OQ-P3 (a))
  -> the settings stamp -> INSERT the payment INITIATED with its order-request lease -> history seq 1 ->
  `on_initiated` -> the idempotency record IN_PROGRESS -> audit.
* **`create_order(receipt=PY-...)`**, outside any transaction, only by the request that holds the lease
  (review H-3). The fake is idempotent on the receipt; an adapter that is not must emulate it.
* **Tx2**: `handler.acquire(RECORD_ORDER)` -> the payment row -> still INITIATED: record the gateway order,
  PENDING, history, audit; otherwise report the current state (never PENDING after EXPIRED, race 8) -> the
  record COMPLETED. The response is built from the stored row, never from the gateway's reply.

The payment is inserted only here, and the amount comes only from the target's quote: initiation accepts no
coin field and no amount from the client (FR-PAY-1).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction

from apps.accounts import throttles
from apps.accounts.models import Account, AccountState, SecurityState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError, ErrorCode
from apps.festival.stamp import config_stamp
from apps.idempotency import records

from . import clock, locking, refs, registry, state
from .adapters.base import GatewayUnavailable
from .adapters.registry import AdapterUnavailable, get_adapter, provider_name
from .models import Payment
from .payables import Payable, PayableMisuse, PayableRefusal, Purpose
from .types import FLOW_OF, DeadlineSource, Reason, Source, State, TargetType

logger = logging.getLogger(__name__)

SCOPE = "payments-initiate"
LEASE_SECONDS = 60  # how long one request owns the gateway call that creates a payment's order
NOT_FOUND = "Not found."


class _Restart(Exception):
    """Another request claimed this key between the lookup and the claim: run Tx1 again as a replay."""


@dataclass(frozen=True)
class Plan:
    payment_id: int
    create_order: bool
    replayed: bool
    refusal: ApiError | None = None  # raised after Tx1 commits, so what the refusal wrote is kept


@dataclass(frozen=True)
class Result:
    payment: Payment
    replayed: bool


def _not_found() -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)


def _busy(key_field: str, message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={key_field: message})


def initiate(
    *, payer: Account, target_type: str, target_ref: str, key: str, correlation_id: uuid.UUID
) -> Result:
    """Start (or resume, or replay) the payment for the payer's own target. Raises `ApiError` for every
    refusal and `GatewayUnavailable` when the gateway cannot be reached (the caller answers 503)."""
    handler = registry.get(target_type)
    if handler is None:
        raise _not_found()
    target_id = handler.resolve(ref=target_ref, payer_id=payer.pk)  # S-2: a plain read, no lock
    if target_id is None:
        raise _not_found()
    try:
        get_adapter()  # fail closed before anything is written: no adapter configured means no payment starts
    except AdapterUnavailable as unavailable:
        raise GatewayUnavailable("No payment gateway is configured.") from unavailable
    fingerprint = records.request_hash({"target_type": target_type, "target_id": target_ref})
    existing = records.lookup(account_id=payer.pk, scope=SCOPE, key=key)
    if existing is not None and existing.request_hash != fingerprint:
        raise _busy("idempotency_key", "This Idempotency-Key was used with a different request.")
    if existing is None or existing.state != records.COMPLETED:
        # Every gateway call is counted per payer; a replay of a finished request is not one.
        throttles.AttemptLimiter(throttles.PAYMENT_ORDERS_PER_ACCOUNT).consume(payer.pk).enforce()
    plan: Plan | None = None
    for _ in range(2):
        try:
            plan = retry_on_conflict(
                lambda: _tx1(
                    handler, payer.pk, target_type, target_id, target_ref, key, fingerprint, correlation_id
                )
            )
            break
        except _Restart:
            continue
    if plan is None:
        raise _busy("idempotency_key", "A request with this Idempotency-Key is still being processed.")
    if plan.refusal is not None:
        raise plan.refusal
    if plan.create_order:
        payment = _create_gateway_order(handler, plan.payment_id, correlation_id)
    else:
        payment = Payment.objects.get(pk=plan.payment_id)
    return Result(payment=payment, replayed=plan.replayed)


# --- Tx1 -----------------------------------------------------------------------------------------------


def _refused(refusal: PayableRefusal) -> ApiError:
    return ApiError(
        ErrorCode(refusal.code), refusal.message, status=409, errors={refusal.field: refusal.message}
    )


def _lookup_record(*, account_id: int, key: str):
    """The idempotency pre-check; a test hook replaces it to prove the constraint path converges."""
    return records.lookup(account_id=account_id, scope=SCOPE, key=key)


def _lease_active(payment: Payment, now) -> bool:
    return payment.order_lease_until is not None and payment.order_lease_until > now


def _tx1(
    handler: Payable,
    payer_id: int,
    target_type: str,
    target_id: int,
    target_ref: str,
    key: str,
    fingerprint: str,
    correlation_id: uuid.UUID,
) -> Plan:
    with transaction.atomic():
        lock = handler.acquire(
            target_id=target_id, purpose=Purpose.INITIATE, actor_id=None, skip_locked=False
        )
        if lock is None:
            raise _not_found()
        locking.require_live(lock, target_type=target_type, target_id=target_id)
        locking.require_purpose(lock, Purpose.INITIATE)
        payer = Account.objects.filter(pk=payer_id).first()  # re-read after the payer's G1 lock was granted
        if payer is None or payer.state != AccountState.ACTIVE or payer.security_state != SecurityState.NONE:
            raise ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, "Your account is not active.", status=403)
        now = clock.now()
        record = _lookup_record(account_id=payer_id, key=key)
        if record is not None:
            if record.request_hash != fingerprint:
                raise _busy("idempotency_key", "This Idempotency-Key was used with a different request.")
            return _resume(handler, lock, record, now, payer_id, correlation_id)
        return _create(
            handler, lock, payer_id, target_type, target_id, target_ref, key, fingerprint, now, correlation_id
        )


def _resume(handler: Payable, lock, record, now, payer_id: int, correlation_id: uuid.UUID) -> Plan:
    payment = Payment.objects.filter(ref=record.resource_ref).first()
    if payment is None:
        raise PayableMisuse("An idempotency record names no payment.")
    payment = locking.lock_payment(payment.pk, skip_locked=False)
    wants_order = (
        payment.state == State.INITIATED and payment.gateway_order_id is None and now < payment.expires_at
    )
    if wants_order:
        if _lease_active(payment, now):
            raise _busy("idempotency_key", "A request with this Idempotency-Key is still being processed.")
        # A payable may forbid a first order for a payment it admitted earlier (4.11b2: top-ups closed).
        recheck = getattr(handler, "recheck_new_order", None)
        if recheck is not None:
            try:
                recheck(lock=lock)
            except PayableRefusal as refusal:
                _supersede(payment, correlation_id, payer_id)
                return Plan(payment.pk, create_order=False, replayed=True, refusal=_refused(refusal))
        Payment.objects.filter(pk=payment.pk).update(order_lease_until=now + timedelta(seconds=LEASE_SECONDS))
        return Plan(payment.pk, create_order=True, replayed=True)
    if record.state == records.IN_PROGRESS:
        _complete_record(record, Payment.objects.get(pk=payment.pk), handler)
    return Plan(payment.pk, create_order=False, replayed=True)


def _create(
    handler: Payable,
    lock,
    payer_id: int,
    target_type: str,
    target_id: int,
    target_ref: str,
    key: str,
    fingerprint: str,
    now,
    correlation_id: uuid.UUID,
) -> Plan:
    from . import api as payments_api

    if payments_api.succeeded_payment(target_type=target_type, target_id=target_id) is not None:
        raise ApiError(
            ErrorCode.ORDER_ALREADY_PAID,
            "This order is already paid.",
            status=409,
            errors={"target": "Already paid."},
        )
    try:
        quote = handler.quote(lock=lock)
    except PayableRefusal as refusal:
        raise _refused(refusal) from refusal
    open_row = (
        Payment.objects.filter(
            target_type=target_type, target_id=target_id, state__in=[State.INITIATED, State.PENDING]
        )
        .order_by("-id")
        .first()
    )
    if open_row is not None:
        stale = open_row.state == State.INITIATED and open_row.gateway_order_id is None
        if not stale or _lease_active(open_row, now):
            raise _busy("target", f"A payment is already in progress for this order: {open_row.ref}.")
        _supersede(open_row, correlation_id, payer_id)
    stamp = config_stamp()
    window = now + timedelta(minutes=stamp.values["payment_pending_timeout_minutes"])
    if quote.not_after is not None and quote.not_after <= window:
        expires_at, deadline_source = quote.not_after, DeadlineSource.TARGET
    else:
        expires_at, deadline_source = window, DeadlineSource.SETTING
    payment = _insert(
        payer_id,
        target_type,
        target_id,
        quote.amount_paise,
        expires_at,
        deadline_source,
        stamp.version,
        now,
        correlation_id,
    )
    state.write_history(
        payment,
        State.INITIATED.value,
        source=Source.INITIATE.value,
        reason="",
        receipt_id=None,
        actor_id=None,
        correlation_id=correlation_id,
    )
    handler.on_initiated(lock=lock, payment=state.payment_view(payment, correlation_id=correlation_id))
    try:
        records.claim(
            account_id=payer_id, scope=SCOPE, key=key, request_hash=fingerprint, resource_ref=payment.ref
        )
    except records.KeyConflict as conflict:
        raise _Restart from conflict
    payer_row = Account.objects.get(pk=payer_id)
    audit.record(
        AuditAction.PAYMENT_INITIATED,
        actor=payer_row,
        correlation_id=correlation_id,
        participant=payer_row,
        target=("payment", payment.ref),
        new_status=State.INITIATED.value,
        metadata={
            "payment": payment.ref,
            "flow": payment.flow,
            "target_type": target_type,
            "target_ref": target_ref,
            "amount_paise": payment.amount_paise,
            "currency": payment.currency,
            "expires_at": payment.expires_at.isoformat(),
            "deadline_source": str(deadline_source),
            "settings_version": stamp.version,
        },
    )
    return Plan(payment.pk, create_order=True, replayed=False)


def _supersede(open_row: Payment, correlation_id: uuid.UUID, payer_id: int) -> None:
    """OQ-P3 (a): a stale INITIATED payment with no gateway order is cancelled when a new one starts, or when
    its payable refuses it a first order."""
    row = locking.lock_payment(open_row.pk, skip_locked=False)
    if row is None or row.state != State.INITIATED or row.gateway_order_id is not None:
        raise _busy("target", "A payment is already in progress for this order.")
    moved = state.move(
        row,
        State.CANCELLED,
        source=Source.INITIATE,
        reason=Reason.SUPERSEDED.value,
        correlation_id=correlation_id,
        fields={"terminal_reason": Reason.SUPERSEDED.value},
    )
    state.audit_change(
        moved,
        from_state=State.INITIATED.value,
        source=Source.INITIATE,
        reason=Reason.SUPERSEDED.value,
        actor=None,
        correlation_id=correlation_id,
    )


def _insert(
    payer_id,
    target_type,
    target_id,
    amount_paise,
    expires_at,
    deadline_source,
    settings_version,
    now,
    correlation_id,
) -> Payment:
    for _ in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return Payment.objects.create(
                    ref=refs.new_ref(),
                    flow=FLOW_OF[TargetType(target_type)].value,
                    target_type=target_type,
                    target_id=target_id,
                    payer_id=payer_id,
                    amount_paise=amount_paise,
                    currency="INR",
                    state=State.INITIATED.value,
                    provider=provider_name(),
                    expires_at=expires_at,
                    deadline_source=deadline_source.value,
                    settings_version_id=settings_version,
                    order_lease_until=now + timedelta(seconds=LEASE_SECONDS),
                    correlation_id=correlation_id,
                    state_changed_at=now,
                )
        except IntegrityError as exc:
            text = str(exc)
            if "pay_ref_key" in text:
                continue
            if "pay_one_open" in text:
                raise _busy("target", "A payment is already in progress for this order.") from exc
            raise
    raise RuntimeError("Could not allocate a unique payment reference.")


def _complete_record(record, payment: Payment, handler: Payable) -> None:
    from .serializers import payment_payload

    records.complete(record, status_code=201, response={"payment": payment_payload(payment, handler)})


# --- the gateway call and Tx2 --------------------------------------------------------------------------


def _create_gateway_order(handler: Payable, payment_id: int, correlation_id: uuid.UUID) -> Payment:
    payment = Payment.objects.get(pk=payment_id)
    try:
        adapter = get_adapter()
        order = adapter.create_order(
            receipt=payment.ref,
            amount_paise=payment.amount_paise,
            currency=payment.currency,
            expires_at=payment.expires_at,
        )
    except (GatewayUnavailable, AdapterUnavailable) as failure:
        _release_lease(handler, payment_id)
        raise GatewayUnavailable("The payment gateway could not be reached.") from failure
    return retry_on_conflict(lambda: _tx2(handler, payment_id, order.gateway_order_id, correlation_id))


def _release_lease(handler: Payable, payment_id: int) -> None:
    """The gateway call failed: give the lease back so the same key can resume at once. Best effort."""
    try:
        with transaction.atomic():
            plain = Payment.objects.get(pk=payment_id)
            lock = handler.acquire(
                target_id=plain.target_id, purpose=Purpose.INITIATE, actor_id=None, skip_locked=False
            )
            if lock is None:
                return
            row = locking.lock_payment(payment_id, skip_locked=False)
            if row is not None and row.state == State.INITIATED:
                Payment.objects.filter(pk=payment_id).update(order_lease_until=None)
    except Exception:  # noqa: BLE001  (best effort: the lease expires by itself)
        logger.warning("Could not release an order-request lease; it expires on its own.")


def _tx2(handler: Payable, payment_id: int, gateway_order_id: str, correlation_id: uuid.UUID) -> Payment:
    with transaction.atomic():
        plain = Payment.objects.get(pk=payment_id)
        lock = handler.acquire(
            target_id=plain.target_id, purpose=Purpose.RECORD_ORDER, actor_id=None, skip_locked=False
        )
        if lock is None:
            raise PayableMisuse("The payment's target does not exist.")
        locking.require_live(lock, target_type=plain.target_type, target_id=plain.target_id)
        locking.require_purpose(lock, Purpose.RECORD_ORDER)
        payment = locking.lock_payment(payment_id, skip_locked=False)
        if payment.state == State.INITIATED:
            payment = state.move(
                payment,
                State.PENDING,
                source=Source.GATEWAY_ORDER,
                reason="ORDER_RECORDED",
                correlation_id=correlation_id,
                fields={"gateway_order_id": gateway_order_id},
            )
            state.audit_change(
                payment,
                from_state=State.INITIATED.value,
                source=Source.GATEWAY_ORDER,
                reason="ORDER_RECORDED",
                actor=None,
                correlation_id=correlation_id,
            )
        elif payment.gateway_order_id != gateway_order_id:
            # A second order was created for this payment (a lease that ran out during a slow call). It is
            # never recorded; if it is paid its capture is classified ORDER_MISMATCH and listed (review H-3).
            logger.error(
                "Payment %s: the gateway returned an order that is not the recorded one.", payment.ref
            )
        record = records.by_resource(account_id=payment.payer_id, scope=SCOPE, resource_ref=payment.ref)
        if record is not None and record.state == records.IN_PROGRESS:
            _complete_record(record, payment, handler)
        return payment
