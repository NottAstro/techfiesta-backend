"""The redemption flow: scan, start, cancel, lookup, confirm and the expiry releaser (4.12a plan sections 5 to
7; RD-6 to RD-13; adoption fixes H-2, M-1, M-2, M-5, L-1, L-2, L-5, L-6, L-8).

Every mutating service runs inside `engine.run()` (a deadlock retry at the outermost block only) and opens one
`transaction.atomic()` for the business operation. The rate limiter is consumed BEFORE the transaction, so no
Redis call happens under a lock (R6). Keyword-only, never `**` (TD-49 (a)).

LOCK ORDER (plan 5.3, RD-12). `engine.lock()` takes G1 (the participant `FOR KEY SHARE`, a staff actor
`FOR SHARE`) and G3 (the balance row); then G11 (the stall, the item, the allocation: `locks.lock_stock`);
then
G12 (the redemption row, then the hold row inside the engine); then the inserts. `lock_for_hold()` is never
used here: it would take the hold row before the inventory. The releaser never waits (`SKIP LOCKED` at every
step).

The engine is trusted for the coins and this module for the stock: a start moves free -1 and reserved +1, a
confirmation reserved -1 and dispensed +1, a release or expiry reserved -1 and free +1. For PER_VENDOR items
the
allocation row moves with the item row. `replayed=True` from the engine on a path that must write something
new
is an invariant breach (adoption M-2), never a result.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.db.models import F
from django.db.models.functions import Now

from apps.accounts.models import Account, AccountState, Role
from apps.accounts.throttles import (
    REDEMPTION_CODE_MISSES,
    REDEMPTION_SCANS,
    REDEMPTION_STARTS,
    AttemptLimiter,
)
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.ledger import engine, keys
from apps.ledger.engine import Actor, constraint_of
from apps.ledger.errors import IdempotencyMismatch, LedgerMisuse, LedgerRefusal, Refusal
from apps.ledger.models import LedgerEntry
from apps.ledger.sources import Source
from apps.ledger.types import EntryType, HoldKind, HoldState

from .. import locks, payloads, selectors, tokens
from ..codes import draw_code, normalise_code
from ..constants import (
    KEY_PATTERN,
    MAX_ATTEMPTS,
    MAX_PENDING_PER_PARTICIPANT,
    REF_PATTERNS,
    SOURCE_TYPE,
)
from ..errors import (
    CodeMiss,
    InvariantBreach,
    conflict,
    forbidden,
    invalid,
    not_found,
    out_of_stock,
    vendor_suspended,
)
from ..models import Allocation, InventoryItem, Redemption, StallOperator, StockMovement, Vendor
from . import operators

logger = logging.getLogger(__name__)

# Refusals of a start that are recorded as FR-SEC-2 data after the rollback (RD-19).
_AUDITED_REFUSALS = frozenset(
    {
        ErrorCode.VENDOR_SUSPENDED,
        ErrorCode.OUT_OF_STOCK,
        ErrorCode.INSUFFICIENT_COINS,
        ErrorCode.COIN_SPENDING_CLOSED,
        ErrorCode.ACCOUNT_NOT_ACTIVE,
        ErrorCode.VALIDATION_FAILED,
        ErrorCode.NOT_FOUND,
    }
)

_EFFECTS = {  # (d_total, d_remaining, d_reserved, d_dispensed), the CHECK `redemption_movement_effects`
    "RESERVE": (0, -1, 1, 0),
    "RETURN": (0, 1, -1, 0),
    "DISPENSE": (0, 0, -1, 1),
}
_WORDS = {"CONFIRMED": "already collected", "CANCELLED": "cancelled", "EXPIRED": "expired"}


@dataclass(frozen=True)
class Outcome:
    """What a redemption service did: the redemption's reference, whether it was a replay, the HTTP status."""

    ref: str
    replayed: bool = False
    status: int = 200


class _Collision(Exception):
    """A reference or code already used (adoption M-1): draw again."""


# --- Input checks (before any query; a NUL character never reaches PostgreSQL)
# -------------------------------


def _qr_or_404(token: object) -> str:
    qr = tokens.unsign(token)
    if qr is None:
        raise not_found("That QR code is not valid.", "token")
    return qr


def _ref(kind: str, raw: object, *, field: str) -> str:
    if not isinstance(raw, str) or not REF_PATTERNS[kind].fullmatch(raw):
        raise not_found(f"There is no such {kind}.", field)
    return raw


def _key(raw: object) -> str:
    if not isinstance(raw, str) or not KEY_PATTERN.fullmatch(raw):
        raise invalid("idempotency_key", "An Idempotency-Key of 8 to 64 letters, digits, - or _ is required.")
    return raw


def _digest(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _refusal_error(refusal: LedgerRefusal) -> ApiError:
    """The engine's refusals a redemption can meet (plan 8.3)."""
    if refusal.reason == Refusal.ACCOUNT_NOT_ACTIVE:
        return ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, "Your account cannot redeem coins.", status=403)
    if refusal.reason == Refusal.COIN_SPENDING_CLOSED:
        return ApiError(ErrorCode.COIN_SPENDING_CLOSED, "Coin spending has closed.", status=409)
    if refusal.reason == Refusal.INSUFFICIENT_COINS:
        message = "You do not have enough available coins."
        return ApiError(ErrorCode.INSUFFICIENT_COINS, message, status=409, errors={"item": message})
    raise LedgerMisuse(f"Unexpected refusal {refusal.code} from a redemption.") from refusal


# --- Stall state
# ----------------------------------------------------------------------------------------------


def require_open(vendor: Vendor) -> None:
    """The stall takes redemptions only while it is ACTIVE and its account is ACTIVE and still a VENDOR
    (FR-RDM-6, 7; adoption L-6, M-4)."""
    account = Account.objects.filter(pk=vendor.account_id).first()
    if (
        vendor.state != "ACTIVE"
        or account is None
        or account.state != AccountState.ACTIVE
        or account.role != Role.VENDOR
    ):
        raise vendor_suspended()


# --- Stock
# ----------------------------------------------------------------------------------------------------


def move_stock(item: InventoryItem, allocation: Allocation, kind: str) -> None:
    """The counters follow the movement (`redemption_movement_effects`); the CHECKs refuse an impossible
    state."""
    d_total, d_remaining, d_reserved, d_dispensed = _EFFECTS[kind]
    InventoryItem.objects.filter(pk=item.pk).update(
        stock_total=F("stock_total") + d_total,
        stock_remaining=F("stock_remaining") + d_remaining,
        reserved=F("reserved") + d_reserved,
        dispensed=F("dispensed") + d_dispensed,
        updated_at=Now(),
    )
    if item.stock_scope == "PER_VENDOR":
        Allocation.objects.filter(pk=allocation.pk).update(
            stock_total=F("stock_total") + d_total,
            stock_remaining=F("stock_remaining") + d_remaining,
            reserved=F("reserved") + d_reserved,
            dispensed=F("dispensed") + d_dispensed,
            updated_at=Now(),
        )


def _movement(
    *,
    item: InventoryItem,
    allocation: Allocation,
    redemption: Redemption,
    kind: str,
    actor_type: str,
    actor_id: int | None,
    correlation_id: uuid.UUID,
) -> StockMovement:
    d_total, d_remaining, d_reserved, d_dispensed = _EFFECTS[kind]
    return StockMovement.objects.create(
        ref=keys.new_ref("MV-"),
        item_id=item.pk,
        item_scope=item.stock_scope,
        vendor_id=redemption.vendor_id,
        allocation_id=allocation.pk if item.stock_scope == "PER_VENDOR" else None,
        redemption_id=redemption.pk,
        kind=kind,
        direction=None,
        quantity=1,
        d_total=d_total,
        d_remaining=d_remaining,
        d_reserved=d_reserved,
        d_dispensed=d_dispensed,
        reason="",
        actor_type=actor_type,
        actor_id=actor_id,
        request_key=None,
        request_hash=None,
        correlation_id=correlation_id,
    )


def _no_replay(posted, what: str) -> None:
    """Adoption M-2: the engine found a posting already under its key where a new one was due."""
    if posted.replayed:
        raise InvariantBreach(f"The ledger replayed an existing {what} on a path that must write a new one.")


def _entry_ref(entry_id: int) -> str | None:
    return LedgerEntry.objects.filter(pk=entry_id).values_list("ref", flat=True).first()


# --- Scan
# -----------------------------------------------------------------------------------------------------


def scan(*, participant: Account, token: str, correlation_id: uuid.UUID) -> dict:
    """The stall and the items it offers (FR-RDM-11). Writes only an audit row (RD-19)."""
    qr = _qr_or_404(token)
    AttemptLimiter(REDEMPTION_SCANS).consume(participant.pk).enforce()
    with transaction.atomic():
        vendor = Vendor.objects.filter(qr_token=qr).first()
        if vendor is None:
            raise not_found("That QR code is not valid.", "token")
        require_open(vendor)
        allocations = (
            Allocation.objects.filter(vendor_id=vendor.pk, active=True, item__archived_at__isnull=True)
            .select_related("item")
            .order_by("item__name", "item_id")
        )
        offers = [
            payloads.item_offer(a.item, in_stock=selectors.pool_remaining(a.item, a) > 0) for a in allocations
        ]
        audit.record(
            AuditAction.REDEMPTION_QR_SCANNED,
            actor=participant,
            correlation_id=correlation_id,
            participant=participant,
            target=("vendor", vendor.ref),
        )
    return {"stall": payloads.stall_public(vendor), "items": offers}


# --- Start
# ----------------------------------------------------------------------------------------------------


def start(
    *, participant: Account, token: str, item_ref: str, request_key: str, correlation_id: uuid.UUID
) -> Outcome:
    """Hold the coins and reserve one unit (FR-RDM-11, 12, 20, 21). 201, or a replay of the same key and
    body."""
    qr = _qr_or_404(token)
    item_ref = _ref("item", item_ref, field="item")
    key = _key(request_key)
    digest = _digest({"token": token, "item": item_ref})
    AttemptLimiter(REDEMPTION_STARTS).consume(participant.pk).enforce()
    context: dict[str, str] = {}
    try:
        return engine.run(lambda: _start(participant, qr, item_ref, key, digest, correlation_id, context))
    except ApiError as refusal:
        if "vendor" in context and refusal.code in _AUDITED_REFUSALS:
            _audit_refusal(participant, context["vendor"], item_ref, refusal, correlation_id)
        raise


def _audit_refusal(participant, vendor_ref, item_ref, refusal: ApiError, correlation_id) -> None:
    """RD-19: a refused start is data for FR-SEC-2, written after the rollback in its own transaction. The
    metadata names the refusal code (adoption L-5), never the QR token."""
    with transaction.atomic():
        audit.record(
            AuditAction.REDEMPTION_START_REFUSED,
            actor=participant,
            correlation_id=correlation_id,
            participant=participant,
            target=("vendor", vendor_ref),
            metadata={"refusal": str(refusal.code), "item": item_ref},
        )


def _replay_start(existing: Redemption, digest: str) -> Outcome:
    if existing.start_hash != digest:
        raise conflict("idempotency_key", "This Idempotency-Key was already used for a different request.")
    return Outcome(existing.ref, replayed=True, status=201)


def _start(participant, qr, item_ref, key, digest, correlation_id, context) -> Outcome:
    pid = participant.pk
    vendor0 = Vendor.objects.filter(qr_token=qr).first()
    if vendor0 is None:
        raise not_found("That QR code is not valid.", "token")
    context["vendor"] = vendor0.ref
    item0 = InventoryItem.objects.filter(ref=item_ref).first()
    allocation0 = (
        None
        if item0 is None
        else Allocation.objects.filter(item_id=item0.pk, vendor_id=vendor0.pk, active=True).first()
    )
    if item0 is None or allocation0 is None:
        raise not_found("That item is not offered at this stall.", "item")
    with transaction.atomic():
        session = engine.lock(participants=[pid], actor=Actor.participant(pid))  # G1, G3
        # H-2: judged after the lock, so two taps of one key serialise here and the second one replays.
        existing = Redemption.objects.filter(participant_id=pid, start_key=key).first()
        if existing is not None:
            return _replay_start(existing, digest)
        locks.lock_stock(  # G11: the stall, the item, the allocation
            vendor_id=vendor0.pk, item_id=item0.pk, allocation_id=allocation0.pk, vendor_mode=locks.SHARE
        )
        vendor = Vendor.objects.get(pk=vendor0.pk)
        if vendor.qr_token != qr:  # rotated while we waited (FR-RDM-10)
            raise not_found("That QR code is not valid.", "token")
        require_open(vendor)
        item = InventoryItem.objects.get(pk=item0.pk)
        allocation = Allocation.objects.get(pk=allocation0.pk)
        if item.archived_at is not None or not allocation.active:
            raise not_found("That item is not offered at this stall.", "item")
        pending = Redemption.objects.filter(participant_id=pid, state="PENDING").count()
        if pending >= MAX_PENDING_PER_PARTICIPANT:  # ED-06 (RD-16)
            raise conflict("item", f"You can have at most {MAX_PENDING_PER_PARTICIPANT} waiting redemptions.")
        if selectors.pool_remaining(item, allocation) < 1:
            raise out_of_stock()
        return _insert_started(session, vendor, item, allocation, key, digest, correlation_id)


def _insert_started(session, vendor, item, allocation, key, digest, correlation_id) -> Outcome:
    pid = session.participants[0]
    price = item.price_coins
    redemption = hold = None
    for _attempt in range(MAX_ATTEMPTS):
        ref = keys.new_ref("RD-")
        try:
            with transaction.atomic():  # the savepoint: a refused insert takes the hold back with it
                hold = session.hold(
                    participant=pid,
                    kind=HoldKind.REDEMPTION,
                    amount=price,
                    source=Source(SOURCE_TYPE, ref),
                    correlation_id=correlation_id,
                )
                if hold.replayed:  # M-1: never adopt an older hold
                    raise _Collision
                redemption = Redemption.objects.create(
                    ref=ref,
                    participant_id=pid,
                    vendor_id=vendor.pk,
                    item_id=item.pk,
                    allocation_id=allocation.pk,
                    price_coins=price,
                    code=draw_code(),
                    state="PENDING",
                    hold_id=hold.id,
                    hold_entry_id=hold.hold_entry_id,
                    start_key=key,
                    start_hash=digest,
                    correlation_id=correlation_id,
                )
        except (_Collision, IdempotencyMismatch):
            continue
        except LedgerRefusal as refusal:
            raise _refusal_error(refusal) from refusal
        except IntegrityError as exc:
            name = constraint_of(exc)
            if name == "redemption_start_key":  # M-5: the winner of a race on one key
                existing = Redemption.objects.filter(participant_id=pid, start_key=key).first()
                if existing is None:
                    raise
                return _replay_start(existing, digest)
            if name in _REDRAW_ON:
                continue
            raise
        break
    else:
        raise InvariantBreach("Could not draw an unused redemption reference or code.")
    movement = _movement(
        item=item,
        allocation=allocation,
        redemption=redemption,
        kind="RESERVE",
        actor_type="PARTICIPANT",
        actor_id=pid,
        correlation_id=correlation_id,
    )
    move_stock(item, allocation, "RESERVE")
    audit.record(
        AuditAction.REDEMPTION_STARTED,
        actor=session.accounts[pid],
        correlation_id=correlation_id,
        participant=session.accounts[pid],
        target=("redemption", redemption.ref),
        new_status="PENDING",
        metadata={
            "vendor": vendor.ref,
            "item": item.ref,
            "price_coins": price,
            "hold": hold.ref,
            "transaction_id": _entry_ref(redemption.hold_entry_id),
            "movement": movement.ref,
            "expires_at": payloads.iso(hold.expires_at),
        },
    )
    return Outcome(redemption.ref, replayed=False, status=201)


_REDRAW_ON = frozenset(
    {
        "redemption_ref_key",
        "redemption_hold_key",
        "redemption_hold_entry_key",
        "redemption_code_key",
        "ledger_hold_source_key",
        "ledger_entry_idempotency_key",
    }
)


# --- Cancel
# ---------------------------------------------------------------------------------------------------


def cancel(*, participant: Account, ref: str, correlation_id: uuid.UUID) -> Outcome:
    """The participant cancels a waiting redemption (FR-RDM-15): the hold is released and the unit
    returned."""
    ref = _ref("redemption", ref, field="redemption")
    return engine.run(lambda: _cancel(participant, ref, correlation_id))


def _cancel(participant: Account, ref: str, correlation_id: uuid.UUID) -> Outcome:
    pid = participant.pk
    row0 = Redemption.objects.filter(ref=ref, participant_id=pid).first()  # participant_id never changes
    if row0 is None:
        raise not_found("There is no such redemption.")
    with transaction.atomic():
        session = engine.lock(participants=[pid], actor=Actor.participant(pid))  # G1, G3
        locks.lock_stock(  # G11: the stall `FOR KEY SHARE` (the movement row references it)
            vendor_id=row0.vendor_id,
            item_id=row0.item_id,
            allocation_id=row0.allocation_id,
            vendor_mode=locks.KEY_SHARE,
        )
        locks.lock_redemption(row0.pk)  # G12
        row = Redemption.objects.get(pk=row0.pk)
        if row.state == "CANCELLED":
            return Outcome(row.ref, replayed=True, status=200)
        if row.state != "PENDING":
            raise conflict("state", f"This redemption is {row.state.lower()}.")
        item = InventoryItem.objects.get(pk=row.item_id)
        allocation = Allocation.objects.get(pk=row.allocation_id)
        entry = session.release(hold_id=row.hold_id, correlation_id=correlation_id)
        _no_replay(entry, "release")
        movement = _movement(
            item=item,
            allocation=allocation,
            redemption=row,
            kind="RETURN",
            actor_type="PARTICIPANT",
            actor_id=pid,
            correlation_id=correlation_id,
        )
        move_stock(item, allocation, "RETURN")
        Redemption.objects.filter(pk=row.pk).update(
            state="CANCELLED", return_entry_id=entry.id, cancelled_at=session.instant, updated_at=Now()
        )
        audit.record(
            AuditAction.REDEMPTION_CANCELLED,
            actor=session.accounts[pid],
            correlation_id=correlation_id,
            participant=session.accounts[pid],
            target=("redemption", row.ref),
            previous_status="PENDING",
            new_status="CANCELLED",
            metadata={"return_transaction_id": entry.ref, "movement": movement.ref},
        )
        return Outcome(row.ref, replayed=False, status=200)


# --- Lookup and the waiting list (the stall)
# -----------------------------------------------------------------


def stall_context(account: Account) -> operators.StallContext:
    return operators.stall_context(account)


def stall_for(account: Account) -> Vendor:
    return stall_context(account).vendor


def holds(*, stall_account: Account) -> list[dict]:
    """The stall's waiting, unexpired redemptions (FR-RDM-12c). Never the code (RD-10)."""
    vendor = stall_context(stall_account).vendor
    with read_snapshot():
        vendor = Vendor.objects.get(pk=vendor.pk)
        require_open(vendor)
        now = selectors.database_now()
        return [payloads.handover_row(row) for row in selectors.pending_at(vendor.pk, now)]


def lookup(*, stall_account: Account, code: str) -> dict:
    """Name, item and reference for a typed code at THIS stall; writes nothing (FR-RDM-12a, RD-10). A code at
    another stall, or an unknown one, is a 404 miss charged to the stall's limit (adoption L-1, L-2)."""
    vendor = stall_context(stall_account).vendor
    normalised = normalise_code(code)
    reservation = AttemptLimiter(REDEMPTION_CODE_MISSES).reserve(vendor.pk)  # before any lock (R6)
    miss = False
    try:
        with read_snapshot():
            vendor = Vendor.objects.get(pk=vendor.pk)
            require_open(vendor)
            row = None
            if normalised is not None:
                row = (
                    selectors.redemptions()
                    .select_related("participant")
                    .filter(vendor_id=vendor.pk, code=normalised)
                    .first()
                )
            if row is None:
                miss = True
                raise not_found("That code is not recognised at this stall.", "code")
            if row.state != "PENDING":
                raise conflict("code", f"That code is {_WORDS[row.state]}.")
            if row.expires_at <= selectors.database_now():
                raise conflict("code", "That code is expired.")
            return payloads.handover_row(row)
    finally:
        reservation.settle() if miss else reservation.refund()


# --- Confirm
# --------------------------------------------------------------------------------------------------


def confirm(
    *,
    stall_account: Account,
    ref: str,
    code: str | None,
    request_key: str,
    correlation_id: uuid.UUID,
) -> Outcome:
    """The stall confirms a handover (FR-RDM-13, 16). `code` is given when it was typed (re-checked under the
    lock, FR-RDM-12a); a selection from the waiting list sends none (FR-RDM-12c)."""
    ref = _ref("redemption", ref, field="redemption")
    key = _key(request_key)
    if code is not None and not isinstance(code, str):
        raise invalid("code", "Must be text.")
    typed = None if code is None else normalise_code(code)
    ctx = stall_context(stall_account)
    vendor = ctx.vendor
    reservation = None
    if code is not None:  # a typed code counts against the stall's miss limit until it matches
        reservation = AttemptLimiter(REDEMPTION_CODE_MISSES).reserve(vendor.pk)
    try:
        outcome = engine.run(
            lambda: _confirm(stall_account, ctx, ref, code is not None, typed, key, correlation_id)
        )
    except CodeMiss:
        if reservation is not None:
            reservation.settle()  # a wrong code stays counted
        raise
    except BaseException:
        if reservation is not None:
            reservation.refund()
        raise
    if reservation is not None:
        reservation.refund()
    return outcome


def _confirm(
    stall_account, ctx: operators.StallContext, ref, was_typed, typed, key, correlation_id
) -> Outcome:
    vendor0 = ctx.vendor
    row0 = Redemption.objects.filter(ref=ref, vendor_id=vendor0.pk).first()
    if row0 is None:
        raise not_found("There is no such redemption at this stall.")
    if Redemption.objects.filter(vendor_id=vendor0.pk, confirm_key=key).exclude(pk=row0.pk).exists():
        raise conflict("idempotency_key", "This Idempotency-Key was already used for a different request.")
    pid = row0.participant_id
    allowed_roles = frozenset({Role.VENDOR}) if ctx.role == ctx.PRIMARY else frozenset({Role.VOLUNTEER})
    with transaction.atomic():
        session = engine.lock(  # G1 (the participant `KEY SHARE`, the stall caller `SHARE`) and G3
            participants=[pid], actor=Actor.staff(stall_account.pk, roles=allowed_roles)
        )
        if ctx.role == ctx.OPERATOR:
            if ctx.assignment is None:
                raise forbidden("This Volunteer has no live stall assignment.")
            locks.lock_operator(ctx.assignment.pk, locks.SHARE)  # G11: assignment before stall
            live = StallOperator.objects.filter(
                pk=ctx.assignment.pk,
                vendor_id=vendor0.pk,
                account_id=stall_account.pk,
                ended_at__isnull=True,
            ).first()
            if live is None:
                raise forbidden("Your stall assignment has ended.")
        locks.lock_stock(
            vendor_id=row0.vendor_id,
            item_id=row0.item_id,
            allocation_id=row0.allocation_id,
            vendor_mode=locks.SHARE,
        )
        vendor = Vendor.objects.get(pk=vendor0.pk)
        require_open(vendor)
        locks.lock_redemption(row0.pk)  # G12
        row = Redemption.objects.get(pk=row0.pk)
        if row.state == "CONFIRMED" and row.confirm_key == key:
            return Outcome(row.ref, replayed=True, status=200)
        if row.state != "PENDING":
            raise conflict("code", f"That redemption is {_WORDS.get(row.state, row.state.lower())}.")
        if was_typed and typed != row.code:
            raise CodeMiss
        item = InventoryItem.objects.get(pk=row.item_id)
        allocation = Allocation.objects.get(pk=row.allocation_id)
        try:
            debit = session.settle(hold_id=row.hold_id, correlation_id=correlation_id)
        except LedgerRefusal as refusal:
            if refusal.reason in (Refusal.HOLD_EXPIRED, Refusal.HOLD_NOT_ACTIVE):
                raise conflict("code", "That code is expired or already used.") from refusal
            raise
        _no_replay(debit, "settlement")
        settlement = session.note(
            participant=pid,
            type=EntryType.VENDOR_SETTLEMENT,
            amount=row.price_coins,
            source=Source(SOURCE_TYPE, row.ref),
            correlation_id=correlation_id,
        )
        _no_replay(settlement, "vendor settlement")
        movement = _movement(
            item=item,
            allocation=allocation,
            redemption=row,
            kind="DISPENSE",
            actor_type="STAFF",
            actor_id=stall_account.pk,
            correlation_id=correlation_id,
        )
        move_stock(item, allocation, "DISPENSE")
        method = "CODE" if was_typed else "SELECTION"
        try:
            with transaction.atomic():
                Redemption.objects.filter(pk=row.pk).update(
                    state="CONFIRMED",
                    debit_entry_id=debit.id,
                    settlement_entry_id=settlement.id,
                    confirmed_by_id=vendor.account_id,
                    operator_account_id=stall_account.pk,
                    confirm_method=method,
                    confirm_key=key,
                    confirmed_at=session.instant,
                    updated_at=Now(),
                )
        except IntegrityError as exc:
            if constraint_of(exc) == "redemption_confirm_key":  # M-5
                raise conflict(
                    "idempotency_key", "This Idempotency-Key was already used for a different request."
                ) from exc
            raise
        audit.record(
            AuditAction.REDEMPTION_CONFIRMED,
            actor=session.actor_account,
            correlation_id=correlation_id,
            participant=session.accounts[pid],
            target=("redemption", row.ref),
            previous_status="PENDING",
            new_status="CONFIRMED",
            metadata={
                "method": method,
                "item": item.ref,
                "price_coins": row.price_coins,
                "debit_transaction_id": debit.ref,
                "settlement_transaction_id": settlement.ref,
                "movement": movement.ref,
                "operator": stall_account.pk,
                "operator_role": ctx.role,
            },
        )
        return Outcome(row.ref, replayed=False, status=200)


# --- Expiry (the releaser registered in `RedemptionConfig.ready()`)
# -------------------------------------------


def release_expired_redemption(hold_id: int, correlation_id: uuid.UUID) -> bool:
    """Release one expired REDEMPTION hold and return its unit, in one commit (FR-RDM-14; plan 7; adoption
    L-8).
    Never waits: every lock is `SKIP LOCKED` and a busy row means "next run". An orphan hold (no redemption)
    raises `LedgerMisuse`: the job logs it and the hold stays ACTIVE (fail closed)."""
    row0 = Redemption.objects.filter(hold_id=hold_id).first()
    if row0 is None:
        raise LedgerMisuse(f"The redemption hold {hold_id} has no redemption row.")
    pid = row0.participant_id
    with transaction.atomic():  # the releaser opens its own block (L-8)
        session = engine.lock(participants=[pid], actor=Actor.system(), skip_locked=True)
        if session is None:
            return False
        if not locks.lock_stock(
            vendor_id=row0.vendor_id,
            item_id=row0.item_id,
            allocation_id=row0.allocation_id,
            vendor_mode=locks.KEY_SHARE,
            skip_locked=True,
        ):
            return False
        if not locks.lock_redemption(row0.pk, skip_locked=True):
            return False
        hold = session.lock_hold(hold_id, skip_locked=True)
        if hold is None:
            return False
        row = Redemption.objects.get(pk=row0.pk)
        if (
            row.state != "PENDING"
            or hold.state != HoldState.ACTIVE.value
            or hold.expires_at is None
            or hold.expires_at > session.instant
        ):
            return False
        item = InventoryItem.objects.get(pk=row.item_id)
        allocation = Allocation.objects.get(pk=row.allocation_id)
        entry = session.release(hold_id=hold_id, correlation_id=correlation_id)
        _no_replay(entry, "release")
        movement = _movement(
            item=item,
            allocation=allocation,
            redemption=row,
            kind="RETURN",
            actor_type="SYSTEM",
            actor_id=None,
            correlation_id=correlation_id,
        )
        move_stock(item, allocation, "RETURN")
        Redemption.objects.filter(pk=row.pk).update(
            state="EXPIRED", return_entry_id=entry.id, expired_at=session.instant, updated_at=Now()
        )
        audit.record(
            AuditAction.REDEMPTION_EXPIRED,
            actor=audit.SYSTEM,
            correlation_id=correlation_id,
            participant=session.accounts[pid],
            target=("redemption", row.ref),
            previous_status="PENDING",
            new_status="EXPIRED",
            metadata={"return_transaction_id": entry.ref, "movement": movement.ref},
        )
        return True
