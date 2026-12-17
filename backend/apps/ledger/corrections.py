"""Manual adjustments, approvals and reversals (4.4b plan sections 3, 5; AJ-1 to AJ-20; FR-LDG-13 to 17).

The workflow is a consumer of the ledger engine like any other (AJ-1): it never writes entries, holds or
balances, and it is the ONLY module that posts the correction types (`MANUAL_CREDIT`, `MANUAL_DEBIT`,
`ADJUSTMENT`, `REVERSAL`): an AST guard (`tests/ledger/test_correction_guards.py`) fails when any other
module in `apps/` calls `.adjust(`, `.reverse(entry_id=...)` or an engine posting whose `type=` is one of
them, and `ledger_verify` checks that every such entry is the applied entry of exactly one APPLIED request
(review M-3).

Every adjustment and reversal is a request row, including one applied at once (AJ-4): the row is the business
source of the entry's key (`<TYPE>:coin_adjustment:<AJ ref>:<participant>`; a reversal is keyed by its target
entry, `REVERSAL:entry:<target>:<participant>`), the idempotency anchor (AJ-12) and FR-ANL-11's record.

THE RULE (SD-114 (3), AJ-5, AJ-6), judged once at request time under the G1 re-read of the actor's role:

    Admin                 applies at once, any amount
    Coin Manager          waits for an Admin when the threshold is unset, or the amount is more than it
                          (strictly; per request); a reversal always waits

Funds (AJ-10): no hold is placed for a pending debit (a hold lowers the available balance, which FR-LDG-16
forbids while pending). Funds are checked at the request (an early 409) and with authority at approval (409
`INSUFFICIENT_COINS`; the request stays pending). The engine refuses a short debit as well (`_need_funds`), so
the pre-check is a second layer, not the only one (review L-1). Corrections apply in every account state and
after the cut-off (SD-114 (2), SD-115).

LOCK ORDER (plan 5.3; 4.3 plan 10.1): create and approve call `engine.lock()` once: G1 the actor `FOR SHARE`
(re-read as stored now, AUD-30) and the participant `FOR KEY SHARE` in one ascending pass, then G3 the balance
row `FOR NO KEY UPDATE`; then G12 the request row `FOR NO KEY UPDATE` (approval). Reject and cancel never call
`lock()`: they lock the participant and the actor at G1 (review L-4: the audit row's participant foreign key
would otherwise be an unheld implicit lock), then the request row. Nothing holding a request row waits at
G1 or G3, so no cycle exists.

Services are keyword-only and never take `**` (TD-49 (a)). Each runs through `engine.run()` (TD-22: a deadlock
or serialization failure rolls the whole transaction back and runs it again) and raises `ApiError` for every
refusal, so nothing is written on one: the refusal leaves the atomic block.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from django.db import IntegrityError, connection, transaction
from django.db.models.functions import Now

from apps.accounts import purge_hooks
from apps.accounts.identifiers import UID_PATTERN
from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.festival.models import PlatformSettings

from . import engine, event_guard, keys, locks, selectors
from .engine import STAFF, Actor, constraint_of
from .engine import _clean_reason as clean_reason
from .errors import LedgerMisuse, LedgerRefusal, Refusal
from .models import AdjustmentRequest, LedgerEntry, ReversalRequest
from .sources import Source
from .types import AdjustmentKind, Direction, EntryType, GatewayReason, RequestState

SOURCE_TYPE = "coin_adjustment"
MAX_AMOUNT = engine.MAX_AMOUNT
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$", re.ASCII)
TX_PATTERN = re.compile(r"^TX-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
PY_PATTERN = re.compile(r"^PY-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
NOT_ACCEPTED = "This field is not accepted."

_REQUESTERS = frozenset({Role.ADMIN, Role.COIN_MANAGER})  # who may request (and cancel their own)
_APPROVERS = frozenset({Role.ADMIN})  # who may approve or reject (FR-LDG-17; AT-PAY-16)


class Kind(StrEnum):
    """Which request table: `adjustment` (MANUAL_CREDIT, MANUAL_DEBIT, ADJUSTMENT) or `reversal`."""

    ADJUSTMENT = "adjustment"
    REVERSAL = "reversal"


_MODEL = {Kind.ADJUSTMENT: AdjustmentRequest, Kind.REVERSAL: ReversalRequest}
_PREFIX = {Kind.ADJUSTMENT: "AJ-", Kind.REVERSAL: "RV-"}
_REF_PATTERN = {
    Kind.ADJUSTMENT: re.compile(r"^AJ-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII),
    Kind.REVERSAL: re.compile(r"^RV-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII),
}
_CONSTRAINT = {Kind.ADJUSTMENT: "adjreq", Kind.REVERSAL: "revreq"}
_AUDIT_TARGET = {Kind.ADJUSTMENT: "coin_adjustment", Kind.REVERSAL: "coin_reversal"}
_ACTIONS = {
    (Kind.ADJUSTMENT, "requested"): AuditAction.COINS_ADJUSTMENT_REQUESTED,
    (Kind.ADJUSTMENT, "approved"): AuditAction.COINS_ADJUSTMENT_APPROVED,
    (Kind.ADJUSTMENT, "rejected"): AuditAction.COINS_ADJUSTMENT_REJECTED,
    (Kind.ADJUSTMENT, "cancelled"): AuditAction.COINS_ADJUSTMENT_CANCELLED,
    (Kind.REVERSAL, "requested"): AuditAction.COINS_REVERSAL_REQUESTED,
    (Kind.REVERSAL, "approved"): AuditAction.COINS_REVERSAL_APPROVED,
    (Kind.REVERSAL, "rejected"): AuditAction.COINS_REVERSAL_REJECTED,
    (Kind.REVERSAL, "cancelled"): AuditAction.COINS_REVERSAL_CANCELLED,
}

# Why an entry cannot be reversed here (AJ-11), most fundamental first. The same codes reach the staff entry
# lookup as `not_reversible_because`.
OBSTACLE_MESSAGES = {
    "REVERSAL": "A reversal cannot be reversed.",
    "TOPUP_LATER": "A top-up reversal is corrected by an adjustment.",
    "EXPIRY_LATER": "An expiry entry cannot be reversed; restore the coins with a manual credit.",
    "NO_BALANCE_EFFECT": "That transaction moved no coins.",
    "ALREADY_REVERSED": "That transaction was already reversed.",
    "REVERSAL_OPEN": "A reversal of that transaction is already waiting or applied.",
}
_NEVER_HERE = {
    EntryType.REVERSAL.value: "REVERSAL",
    EntryType.TOPUP_REVERSAL.value: "TOPUP_LATER",
    EntryType.EXPIRY.value: "EXPIRY_LATER",
}

EvidenceChecker = Callable[[LedgerEntry, str], bool]
_EVIDENCE_REQUIRED_TYPES = frozenset({EntryType.TOPUP_CREDIT.value})
_EVIDENCE_CHECKERS: dict[str, EvidenceChecker] = {}


def register_reversal_evidence(entry_type: EntryType | str, checker: EvidenceChecker) -> None:
    """Register the evidence checker for a reversal target type (4.11a2 X-2, `releasers.register` pattern)."""
    _EVIDENCE_CHECKERS[EntryType(entry_type).value] = checker


def unregister_reversal_evidence(entry_type: EntryType | str) -> None:
    _EVIDENCE_CHECKERS.pop(EntryType(entry_type).value, None)


@dataclass(frozen=True)
class Outcome:
    """What a service did: the request row, the HTTP status (200, 201 or 202), whether it was a replay, and
    the entry it posted (None for a pending, a rejected, a cancelled or a replayed request)."""

    request: AdjustmentRequest | ReversalRequest
    status: int
    replayed: bool = False
    entry: engine.Entry | None = None


# --- Hooks (race tests replace them) ----------------------------------------------------------------------


def after_request_locked() -> None:
    """Called in approve, reject and cancel once the request row is locked (review L-6). A no-op; the race
    tests replace it to pause a holder (races 2 and 3)."""


# --- Errors -----------------------------------------------------------------------------------------------


def _invalid(errors: dict[str, str], message: str = "The request is invalid.") -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors=errors)


def _conflict(field: str, message: str) -> ApiError:
    """409 `VALIDATION_FAILED` with the offending field (CONVENTIONS 3.1: no conflict code exists)."""
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={field: message})


def _not_found(message: str) -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404)


def _insufficient() -> ApiError:
    message = "Not enough available coins."
    return ApiError(ErrorCode.INSUFFICIENT_COINS, message, status=409, errors={"amount": message})


def _api_error(refusal: LedgerRefusal) -> ApiError:
    """The engine's refusals a correction can meet, as the API's (plan 6.3). Anything else cannot happen for a
    correction type and is a programming error (a 500)."""
    if refusal.reason == Refusal.INSUFFICIENT_COINS:
        return _insufficient()
    if refusal.reason in (Refusal.NOT_REVERSIBLE, Refusal.ALREADY_REVERSED):
        return _conflict("transaction_id", refusal.message)
    if refusal.reason == Refusal.INVALID_REASON:
        return _invalid({"reason": refusal.message})
    raise LedgerMisuse(f"Unexpected refusal {refusal.code} from a correction.") from refusal


# --- Validation (before any query; never a 500) -----------------------------------------------------------


def clean_request_key(raw: object) -> str:
    if not isinstance(raw, str) or not KEY_PATTERN.fullmatch(raw):
        raise _invalid(
            {"idempotency_key": "An Idempotency-Key of 8 to 64 letters, digits, - or _ is required."}
        )
    return raw


def clean_ref(kind: Kind, raw: object) -> str:
    """A request reference of the right table, else 404 (a malformed reference names nothing)."""
    if not isinstance(raw, str) or not _REF_PATTERN[kind].fullmatch(raw):
        raise _not_found("There is no such request.")
    return raw


def clean_unique_user_id(raw: object, *, field: str = "unique_user_id") -> str:
    if not isinstance(raw, str) or not raw.isascii() or not UID_PATTERN.fullmatch(raw.upper()):
        raise _invalid({field: "A Unique User ID looks like TF26-XXXXXXXX."})
    return raw.upper()


def _clean_transaction_id(raw: object, field: str) -> str:
    if not isinstance(raw, str) or not TX_PATTERN.fullmatch(raw):
        raise _invalid({field: "A transaction ID looks like TX-XXXXXXXX."})
    return raw


def _clean_gateway_reason(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or raw not in {r.value for r in GatewayReason}:
        raise _invalid({"gateway_reason": "Use DUPLICATE_CHARGE, CHARGEBACK or GATEWAY_REVERSAL."})
    return raw


def _clean_evidence_payment(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not PY_PATTERN.fullmatch(raw):
        raise _invalid({"evidence_payment": "A payment reference looks like PY-XXXXXXXX."})
    return raw


def _clean_text(raw: object, *, required: bool, field: str = "reason") -> str:
    try:
        return clean_reason(raw, required=required)
    except LedgerRefusal as refusal:
        raise _invalid({field: refusal.message}) from refusal


def _clean_amount(raw: object) -> int:
    if type(raw) is not int:
        raise _invalid({"amount": "A whole number of coins is required."})
    if not 1 <= raw <= MAX_AMOUNT:
        raise _invalid({"amount": f"Must be from 1 to {MAX_AMOUNT} coins."})
    return raw


@dataclass(frozen=True)
class _AdjustmentBody:
    unique_user_id: str
    kind: str
    amount: int
    reason: str
    direction: str | None
    linked_transaction_id: str | None

    def digest(self) -> str:
        return _digest(
            {
                "op": "adjust",
                "unique_user_id": self.unique_user_id,
                "kind": self.kind,
                "amount": self.amount,
                "reason": self.reason,
                "direction": self.direction,
                "linked_transaction_id": self.linked_transaction_id,
            }
        )


def _digest(body: dict) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _clean_adjustment(
    *, unique_user_id, kind, amount, reason, direction, linked_transaction_id
) -> _AdjustmentBody:
    """Every field is judged, and every problem is reported together (CONVENTIONS 3)."""
    errors: dict[str, str] = {}

    def attempt(check):
        try:
            return check()
        except ApiError as refused:
            errors.update(refused.errors)
            return None

    uid = attempt(lambda: clean_unique_user_id(unique_user_id))
    clean_amount = attempt(lambda: _clean_amount(amount))
    clean_text = attempt(lambda: _clean_text(reason, required=True))
    valid_kind = isinstance(kind, str) and kind in {k.value for k in AdjustmentKind}
    if not valid_kind:
        errors["kind"] = "Use MANUAL_CREDIT, MANUAL_DEBIT or ADJUSTMENT."
    clean_direction = clean_link = None
    if valid_kind and kind == AdjustmentKind.ADJUSTMENT.value:
        if not isinstance(direction, str) or direction not in {d.value for d in Direction}:
            errors["direction"] = "Use CREDIT or DEBIT."
        else:
            clean_direction = direction
        if linked_transaction_id is None:
            errors["linked_transaction_id"] = "The transaction this adjustment corrects is required."
        else:
            clean_link = attempt(
                lambda: _clean_transaction_id(linked_transaction_id, "linked_transaction_id")
            )
    elif valid_kind:
        if direction is not None:
            errors["direction"] = "Only an ADJUSTMENT has a direction."
        if linked_transaction_id is not None:
            errors["linked_transaction_id"] = "Only an ADJUSTMENT links a transaction."
    if errors:
        raise _invalid(errors)
    return _AdjustmentBody(uid, kind, clean_amount, clean_text, clean_direction, clean_link)


# --- Shared reads and rules -------------------------------------------------------------------------------


def reversal_obstacle(target: LedgerEntry | engine.Entry) -> str | None:
    """Why `target` can never be reversed through this workflow, from its own columns (AJ-11); None when it
    can. Whether it is already reversed, or has an open request, depends on other rows (`open_obstacle`)."""
    obstacle = _NEVER_HERE.get(target.type)
    if obstacle:
        return obstacle
    if target.type in _EVIDENCE_REQUIRED_TYPES and target.type not in _EVIDENCE_CHECKERS:
        return "TOPUP_LATER"
    if target.balance_effect == 0:
        return "NO_BALANCE_EFFECT"
    return None


def open_obstacle(target_id: int, *, own_request_id: int | None = None) -> str | None:
    """Already reversed, or a request that is waiting or applied (AJ-11). Read under the participant's
    locks, so it cannot change before this transaction ends; the partial unique index
    `ledger_revreq_one_open` is the guarantee."""
    if LedgerEntry.objects.filter(
        linked_entry_id=target_id, type__in=[EntryType.REVERSAL.value, EntryType.TOPUP_REVERSAL.value]
    ).exists():
        return "ALREADY_REVERSED"
    open_requests = ReversalRequest.objects.filter(
        target_entry_id=target_id, state__in=[RequestState.PENDING_APPROVAL.value, RequestState.APPLIED.value]
    )
    if own_request_id is not None:  # the request being approved is itself waiting
        open_requests = open_requests.exclude(pk=own_request_id)
    return "REVERSAL_OPEN" if open_requests.exists() else None


def _participant_id(unique_user_id: str) -> int:
    """The PARTICIPANT account a Unique User ID names, in any state (AJ-13), else 404."""
    pk = (
        Account.objects.filter(unique_user_id=unique_user_id, role=Role.PARTICIPANT)
        .values_list("pk", flat=True)
        .first()
    )
    if pk is None:
        raise _not_found("There is no such participant.")
    purge_hooks.refuse_if_purged_id(pk)  # 4.15b D-11: no new adjustment for a purged account
    return pk


def _entry_by_ref(ref: str, what: str) -> LedgerEntry:
    entry = LedgerEntry.objects.filter(ref=ref).first()  # an entry is immutable
    if entry is None:
        raise _not_found(f"There is no such transaction ({what}).")
    return entry


def _rule_inputs() -> tuple[int, int | None]:
    """The settings version and the approval threshold from one statement (4.1 S-4): the threshold judged and
    the version stamped can never disagree (AJ-6)."""
    row = PlatformSettings.objects.values("version", "manual_adjustment_approval_threshold").get(pk=1)
    return row["version"], row["manual_adjustment_approval_threshold"]


def _needs_approval(kind: Kind, role: str, amount: int, threshold: int | None) -> bool:
    """SD-114 (3): only a Coin Manager waits; a reversal always, an adjustment when no threshold is set or the
    amount is strictly more than it."""
    if role != Role.COIN_MANAGER:
        return False
    if kind == Kind.REVERSAL:
        return True
    return threshold is None or amount > threshold


def _is_debit(adjustment_kind: str, direction: str | None) -> bool:
    return adjustment_kind == AdjustmentKind.MANUAL_DEBIT.value or (
        adjustment_kind == AdjustmentKind.ADJUSTMENT.value and direction == Direction.DEBIT.value
    )


def _check_funds(participant_id: int, amount: int) -> None:
    """The funds pre-check of AJ-10 (review L-1: a second layer; the engine's `_need_funds` also refuses)."""
    if amount > selectors.balance_row(participant_id).available_balance:
        raise _insufficient()


def _lock_row(kind: Kind, ref: str):
    """G12: the request row `FOR NO KEY UPDATE` (review M-1: the partial unique index makes the decision
    UPDATE a non-key update, so this mode suffices and a later foreign key to the row cannot upgrade it)."""
    row = _MODEL[kind].objects.select_for_update(no_key=True).filter(ref=ref).first()
    if row is None:
        raise _not_found("There is no such request.")
    return row


def _require_pending(row) -> None:
    if row.state != RequestState.PENDING_APPROVAL.value:
        message = f"This request is not waiting for a decision (it is {row.state})."
        raise _conflict("state", message)


def _entry_ref(entry_id: int | None) -> str:
    if entry_id is None:
        return ""
    return LedgerEntry.objects.filter(pk=entry_id).values_list("ref", flat=True).first() or ""


def _status_of(row) -> int:
    """The status a create answered the first time: 202 when it waited for approval, else 201."""
    return 202 if row.approval_required else 201


# --- Audit (plan 8; FR-RBAC-4's five facts; SD-88: no personal value in metadata) -------------------------


def _metadata(kind: Kind, row, *, entry: engine.Entry | None, extra: dict | None = None) -> dict:
    ref = entry.ref if entry is not None else _entry_ref(row.applied_entry_id)
    shortfall = entry.shortfall if entry is not None else 0
    if kind == Kind.ADJUSTMENT:
        data = {
            "request": row.ref,
            "kind": row.kind,
            "direction": row.direction or "",
            "amount": row.amount,
            "linked_transaction_id": _entry_ref(row.linked_entry_id),
            "approval_required": row.approval_required,
            "transaction_id": ref,
        }
    else:
        data = {
            "request": row.ref,
            "target_transaction_id": _entry_ref(row.target_entry_id),
            "amount": row.amount,
            "transaction_id": ref,
            "shortfall": shortfall,
        }
        if row.gateway_reason is not None:
            data["gateway_reason"] = row.gateway_reason
            data["evidence_payment"] = row.evidence_ref
    return {**data, **(extra or {})}


def _record(
    kind: Kind,
    verb: str,
    *,
    actor: Account | audit._NonAccountActor,
    participant: Account,
    row,
    correlation_id: uuid.UUID,
    reason: str,
    previous_status: str,
    entry: engine.Entry | None = None,
    extra: dict | None = None,
) -> None:
    audit.record(
        _ACTIONS[(kind, verb)],
        actor=actor,
        correlation_id=correlation_id,
        participant=participant,
        target=(_AUDIT_TARGET[kind], row.ref),
        reason=reason,
        previous_status=previous_status,
        new_status=row.state,
        metadata=_metadata(kind, row, entry=entry, extra=extra),
    )


# --- Create (plan 5.2) ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _New:
    kind: Kind
    actor_id: int | None
    participant_id: int
    amount: int
    reason: str
    request_key: str
    request_hash: str
    correlation_id: uuid.UUID
    adjustment_kind: str | None = None  # MANUAL_CREDIT, MANUAL_DEBIT or ADJUSTMENT
    direction: str | None = None
    linked_entry_id: int | None = None
    target_entry_id: int | None = None
    target_entry_type: str | None = None
    gateway_reason: str | None = None
    evidence_ref: str | None = None


def _find_by_key(model, actor_id: int, request_key: str):
    """The pre-check of plan 5.2 step 3: an optimisation. `ledger_*req_request_key` is the guarantee, and the
    race tests bypass this function to prove it."""
    return model.objects.filter(requested_by_id=actor_id, request_key=request_key).first()


def _read_by_key(model, actor_id: int, request_key: str):
    """The same read after a unique violation, which the tests never bypass."""
    return model.objects.filter(requested_by_id=actor_id, request_key=request_key).first()


def _replay(kind: Kind, existing, request_hash: str) -> Outcome:
    """The same Idempotency-Key and body gives the stored request (AJ-12); another body is a conflict."""
    if existing.request_hash != request_hash:
        raise _conflict("idempotency_key", "This Idempotency-Key was already used for a different request.")
    return Outcome(existing, _status_of(existing), replayed=True)


def _post(session: engine.Session, new: _New, ref: str) -> engine.Entry:
    """The entry a request writes. The only place in `apps/` that posts a correction type (review M-3)."""
    source = Source(SOURCE_TYPE, ref)
    try:
        if new.kind == Kind.REVERSAL:
            reversal_type = (
                EntryType.TOPUP_REVERSAL
                if new.target_entry_type == EntryType.TOPUP_CREDIT.value
                else EntryType.REVERSAL
            )
            entry = session.reverse(
                entry_id=new.target_entry_id,
                correlation_id=new.correlation_id,
                reason=new.reason,
                type=reversal_type,
            )
        elif new.adjustment_kind == AdjustmentKind.MANUAL_CREDIT.value:
            entry = session.credit(
                participant=new.participant_id,
                type=EntryType.MANUAL_CREDIT,
                amount=new.amount,
                source=source,
                correlation_id=new.correlation_id,
                reason=new.reason,
            )
        elif new.adjustment_kind == AdjustmentKind.MANUAL_DEBIT.value:
            entry = session.debit(
                participant=new.participant_id,
                type=EntryType.MANUAL_DEBIT,
                amount=new.amount,
                source=source,
                correlation_id=new.correlation_id,
                reason=new.reason,
            )
        else:
            entry = session.adjust(
                participant=new.participant_id,
                direction=Direction(new.direction),
                amount=new.amount,
                linked_entry_id=new.linked_entry_id,
                source=source,
                correlation_id=new.correlation_id,
                reason=new.reason,
            )
    except LedgerRefusal as refusal:
        raise _api_error(refusal) from refusal
    if entry.replayed:  # never for a new request: eligibility is checked under the locks before posting
        raise LedgerMisuse("A correction found an entry already posted under its key.")
    return entry


def _check_reversal_target(target: LedgerEntry, *, own_request_id: int | None = None) -> None:
    """AJ-11, judged under the participant's locks, at the request and again at approval (review L-3): a
    refusal here is a 409 `errors.transaction_id`, never the 500 a replayed `reverse()` would be."""
    obstacle = reversal_obstacle(target) or open_obstacle(target.pk, own_request_id=own_request_id)
    if obstacle:
        raise _conflict("transaction_id", OBSTACLE_MESSAGES[obstacle])


def _refuse_settled_entry(entry_id: int) -> None:
    """ED-11 (4.6f RF-13): a correction of an entry of a SETTLED event is 409. Runs under the participant's
    locks, before the request row."""
    source = LedgerEntry.objects.filter(pk=entry_id).values_list("source_type", "source_id").first()
    if source is not None:
        event_guard.refuse_if_settled(*source)


def _create(new: _New) -> Outcome:
    model = _MODEL[new.kind]
    constraints = _CONSTRAINT[new.kind]
    with transaction.atomic():
        session = engine.lock(
            participants=[new.participant_id], actor=Actor.staff(new.actor_id, roles=_REQUESTERS)
        )
        actor = session.actor_account  # re-read as stored now (AUD-30): a demoted actor was refused above
        existing = _find_by_key(model, actor.pk, new.request_key)
        if existing is not None:
            return _replay(new.kind, existing, new.request_hash)
        if new.kind == Kind.REVERSAL:
            _refuse_settled_entry(new.target_entry_id)  # ED-11, 4.6f RF-13: after G1 and G3, before G12
            _check_reversal_target(LedgerEntry.objects.get(pk=new.target_entry_id))
        elif new.linked_entry_id is not None:
            _refuse_settled_entry(new.linked_entry_id)
        version, threshold = _rule_inputs()
        approval_required = _needs_approval(new.kind, actor.role, new.amount, threshold)
        if new.kind == Kind.ADJUSTMENT and _is_debit(new.adjustment_kind, new.direction):
            # An early 409 (AJ-10); a pending debit holds nothing.
            _check_funds(new.participant_id, new.amount)

        for attempt in range(keys.MAX_ATTEMPTS):
            ref = keys.new_ref(_PREFIX[new.kind])
            try:
                with transaction.atomic():  # the savepoint: a refused insert takes the entry back with it
                    entry = None if approval_required else _post(session, new, ref)
                    row = _insert(new, ref, actor, session, version, threshold, approval_required, entry)
            except IntegrityError as exc:
                name = constraint_of(exc)
                if name == f"ledger_{constraints}_ref_key" and attempt + 1 < keys.MAX_ATTEMPTS:
                    continue  # a reference collided: draw a new one (LG-8)
                existing = _read_by_key(model, actor.pk, new.request_key)
                if existing is not None and name == f"ledger_{constraints}_request_key":
                    return _replay(new.kind, existing, new.request_hash)  # converges on the original
                if name == "ledger_revreq_one_open":
                    raise _conflict("transaction_id", OBSTACLE_MESSAGES["REVERSAL_OPEN"]) from exc
                raise
            break
        participant = session.accounts[new.participant_id]
        _record(
            new.kind,
            "requested",
            actor=actor,
            participant=participant,
            row=row,
            correlation_id=new.correlation_id,
            reason=new.reason,
            previous_status="",
            entry=entry,
        )
        return Outcome(row, 202 if approval_required else 201, entry=entry)


def _insert(
    new: _New, ref: str, actor: Account | None, session, version, threshold, approval_required, entry
):
    """The request row: PENDING_APPROVAL, or APPLIED with its entry when no approval is needed. Explicit
    columns throughout (no `**`)."""
    applied = entry is not None
    common = {
        "ref": ref,
        "participant_id": new.participant_id,
        "amount": new.amount,
        "reason": new.reason,
        "state": (RequestState.APPLIED if applied else RequestState.PENDING_APPROVAL).value,
        "approval_required": approval_required,
        "settings_version_id": version,
        "requested_by_id": None if actor is None else actor.pk,
        "requested_role": "SYSTEM" if actor is None else actor.role,
        "request_key": new.request_key,
        "request_hash": new.request_hash,
        "correlation_id": new.correlation_id,
        "created_at": session.instant,
        "decided_at": session.instant if applied else None,
        "applied_entry_id": entry.id if applied else None,
    }
    if new.kind == Kind.REVERSAL:
        return _create_reversal(common, new)
    return _create_adjustment(common, new, threshold)


def _create_adjustment(common: dict, new: _New, threshold: int | None) -> AdjustmentRequest:
    return AdjustmentRequest.objects.create(
        ref=common["ref"],
        participant_id=common["participant_id"],
        kind=new.adjustment_kind,
        direction=new.direction,
        linked_entry_id=new.linked_entry_id,
        amount=common["amount"],
        reason=common["reason"],
        state=common["state"],
        approval_required=common["approval_required"],
        threshold_seen=threshold,
        settings_version_id=common["settings_version_id"],
        requested_by_id=common["requested_by_id"],
        requested_role=common["requested_role"],
        request_key=common["request_key"],
        request_hash=common["request_hash"],
        correlation_id=common["correlation_id"],
        created_at=common["created_at"],
        decided_by=None,
        decided_at=common["decided_at"],
        decision_reason="",
        applied_entry_id=common["applied_entry_id"],
    )


def _create_reversal(common: dict, new: _New) -> ReversalRequest:
    return ReversalRequest.objects.create(
        ref=common["ref"],
        participant_id=common["participant_id"],
        target_entry_id=new.target_entry_id,
        amount=common["amount"],
        reason=common["reason"],
        state=common["state"],
        approval_required=common["approval_required"],
        settings_version_id=common["settings_version_id"],
        requested_by_id=common["requested_by_id"],
        requested_role=common["requested_role"],
        request_key=common["request_key"],
        request_hash=common["request_hash"],
        correlation_id=common["correlation_id"],
        created_at=common["created_at"],
        decided_by=None,
        decided_at=common["decided_at"],
        decision_reason="",
        applied_entry_id=common["applied_entry_id"],
        gateway_reason=new.gateway_reason,
        evidence_ref=new.evidence_ref,
    )


def request_adjustment(
    *,
    actor_id: int,
    unique_user_id: str,
    kind: str,
    amount: int,
    reason: str,
    direction: str | None,
    linked_transaction_id: str | None,
    request_key: str,
    correlation_id: uuid.UUID,
) -> Outcome:
    """A manual credit, a manual debit or a linked adjustment (FR-LDG-13, 15, 16). 201 when it applied at
    once, 202 when it waits for an Admin."""
    body = _clean_adjustment(
        unique_user_id=unique_user_id,
        kind=kind,
        amount=amount,
        reason=reason,
        direction=direction,
        linked_transaction_id=linked_transaction_id,
    )
    key = clean_request_key(request_key)
    participant_id = _participant_id(body.unique_user_id)
    linked_id = None
    if body.linked_transaction_id is not None:
        linked = _entry_by_ref(body.linked_transaction_id, "linked_transaction_id")
        if linked.participant_id != participant_id:
            raise _conflict("linked_transaction_id", "That transaction belongs to another participant.")
        if linked.balance_effect == 0:  # AJ-7: it must have moved coins
            raise _conflict("linked_transaction_id", OBSTACLE_MESSAGES["NO_BALANCE_EFFECT"])
        linked_id = linked.pk
    new = _New(
        kind=Kind.ADJUSTMENT,
        actor_id=actor_id,
        participant_id=participant_id,
        amount=body.amount,
        reason=body.reason,
        request_key=key,
        request_hash=body.digest(),
        correlation_id=correlation_id,
        adjustment_kind=body.kind,
        direction=body.direction,
        linked_entry_id=linked_id,
    )
    return engine.run(lambda: _create(new))


def request_reversal(
    *,
    actor_id: int,
    transaction_id: str,
    reason: str,
    request_key: str,
    correlation_id: uuid.UUID,
    gateway_reason: str | None = None,
    evidence_payment: str | None = None,
) -> Outcome:
    """A reversal of one settled entry (FR-LDG-14, 17; FR-TOP-15). An Admin's applies at once (201); a Coin
    Manager's always waits for an Admin (202)."""
    errors: dict[str, str] = {}
    tx = clean_reason_text = clean_gateway_reason = clean_evidence = None
    try:
        tx = _clean_transaction_id(transaction_id, "transaction_id")
    except ApiError as refused:
        errors.update(refused.errors)
    try:
        clean_reason_text = _clean_text(reason, required=True)
    except ApiError as refused:
        errors.update(refused.errors)
    try:
        clean_gateway_reason = _clean_gateway_reason(gateway_reason)
    except ApiError as refused:
        errors.update(refused.errors)
    try:
        clean_evidence = _clean_evidence_payment(evidence_payment)
    except ApiError as refused:
        errors.update(refused.errors)
    if errors:
        raise _invalid(errors)
    key = clean_request_key(request_key)
    target = _entry_by_ref(tx, "transaction_id")
    obstacle = reversal_obstacle(target)  # from the entry's own columns (and checker registration): AJ-11
    if obstacle:
        raise _conflict("transaction_id", OBSTACLE_MESSAGES[obstacle])
    is_topup = target.type == EntryType.TOPUP_CREDIT.value
    if is_topup:
        missing: dict[str, str] = {}
        if clean_gateway_reason is None:
            missing["gateway_reason"] = "A gateway reason is required for a top-up reversal."
        if clean_evidence is None:
            missing["evidence_payment"] = "An evidence payment reference is required for a top-up reversal."
        if missing:
            raise _invalid(missing)
    else:
        rejected: dict[str, str] = {}
        if clean_gateway_reason is not None:
            rejected["gateway_reason"] = NOT_ACCEPTED
        if clean_evidence is not None:
            rejected["evidence_payment"] = NOT_ACCEPTED
        if rejected:
            raise _invalid(rejected)
    checker = _EVIDENCE_CHECKERS.get(target.type)
    if checker is not None and not checker(target, clean_evidence):
        raise _conflict("evidence_payment", "That payment is not a successful payment of this top-up.")
    hash_body: dict[str, object] = {"op": "reverse", "transaction_id": tx, "reason": clean_reason_text}
    if is_topup:
        hash_body["gateway_reason"] = clean_gateway_reason
        hash_body["evidence_payment"] = clean_evidence
    new = _New(
        kind=Kind.REVERSAL,
        actor_id=actor_id,
        participant_id=target.participant_id,
        amount=target.abs_effect,
        reason=clean_reason_text,
        request_key=key,
        request_hash=_digest(hash_body),
        correlation_id=correlation_id,
        target_entry_id=target.pk,
        target_entry_type=target.type,
        gateway_reason=clean_gateway_reason if is_topup else None,
        evidence_ref=clean_evidence if is_topup else None,
    )
    return engine.run(lambda: _create(new))


# --- Approve (plan 5.2) -----------------------------------------------------------------------------------


def _participant_of(kind: Kind, ref: str) -> int:
    """The row's participant, read without a lock: the column never changes (the guard trigger)."""
    pk = _MODEL[kind].objects.filter(ref=ref).values_list("participant_id", flat=True).first()
    if pk is None:
        raise _not_found("There is no such request.")
    return pk


def approve(*, actor_id: int, table: Kind, ref: str, note: str | None, correlation_id: uuid.UUID) -> Outcome:
    """An Admin approves a waiting request (FR-LDG-16, 17): the entry is posted with the Admin as actor
    (AJ-9), under the same correlation id as the approval's audit row. Never the requester's own request."""
    table = Kind(table)
    ref = clean_ref(table, ref)
    decision = _clean_text(note, required=False, field="note")
    participant_id = _participant_of(table, ref)
    return engine.run(lambda: _approve(table, actor_id, participant_id, ref, decision, correlation_id))


def _approve(
    table: Kind, actor_id: int, participant_id: int, ref: str, note: str, correlation_id: uuid.UUID
) -> Outcome:
    model = _MODEL[table]
    with transaction.atomic():
        session = engine.lock(participants=[participant_id], actor=Actor.staff(actor_id, roles=_APPROVERS))
        decider = session.actor_account
        entry_id = (
            model.objects.filter(ref=ref)
            .values_list("target_entry_id" if table == Kind.REVERSAL else "linked_entry_id", flat=True)
            .first()
        )
        if entry_id is not None:
            _refuse_settled_entry(entry_id)  # ED-11, 4.6f RF-13: before the request row (G12)
        row = _lock_row(table, ref)
        after_request_locked()
        _require_pending(row)
        if row.requested_by_id == decider.pk:  # AJ-8: never the requester (a Coin Manager promoted later)
            raise ApiError(ErrorCode.FORBIDDEN, "You may not decide your own request.", status=403)
        target_entry_type = None
        if table == Kind.REVERSAL:
            target = LedgerEntry.objects.get(pk=row.target_entry_id)
            _check_reversal_target(target, own_request_id=row.pk)
            target_entry_type = target.type
        elif _is_debit(row.kind, row.direction):
            _check_funds(participant_id, row.amount)  # with authority, now (AJ-10)
        new = _New(
            kind=table,
            actor_id=decider.pk,
            participant_id=participant_id,
            amount=row.amount,
            reason=row.reason,
            request_key=row.request_key,
            request_hash=row.request_hash,
            correlation_id=correlation_id,
            adjustment_kind=getattr(row, "kind", None),
            direction=getattr(row, "direction", None),
            linked_entry_id=getattr(row, "linked_entry_id", None),
            target_entry_id=getattr(row, "target_entry_id", None),
            target_entry_type=target_entry_type,
            gateway_reason=getattr(row, "gateway_reason", None),
            evidence_ref=getattr(row, "evidence_ref", None),
        )
        entry = _post(session, new, ref)
        changed = model.objects.filter(pk=row.pk, state=RequestState.PENDING_APPROVAL.value).update(
            state=RequestState.APPLIED.value,
            decided_by=decider,
            decided_at=session.instant,
            decision_reason=note,
            applied_entry_id=entry.id,
        )
        if changed != 1:
            raise LedgerMisuse("The request was not pending under its lock.")
        row.refresh_from_db()
        _record(
            table,
            "approved",
            actor=decider,
            participant=session.accounts[participant_id],
            row=row,
            correlation_id=correlation_id,
            reason=note,
            previous_status=RequestState.PENDING_APPROVAL.value,
            entry=entry,
            extra={"requested_by_role": row.requested_role},
        )
        return Outcome(row, 200, entry=entry)


# --- Reject and cancel ------------------------------------------------------------------------------------


def reject(*, actor_id: int, table: Kind, ref: str, reason: str, correlation_id: uuid.UUID) -> Outcome:
    """An Admin rejects a waiting request, with a reason (FR-LDG-16). Nothing is posted. Never the requester's
    own request. The reason is staff-only: a participant never sees it (SD-116)."""
    table = Kind(table)
    ref = clean_ref(table, ref)
    text = _clean_text(reason, required=True)
    participant_id = _participant_of(table, ref)
    return engine.run(
        lambda: _close(table, actor_id, participant_id, ref, text, correlation_id, cancel=False)
    )


def cancel(*, actor_id: int, table: Kind, ref: str, reason: str, correlation_id: uuid.UUID) -> Outcome:
    """The requester withdraws a waiting request, with a reason (AJ-8). Nothing is posted."""
    table = Kind(table)
    ref = clean_ref(table, ref)
    text = _clean_text(reason, required=True)
    participant_id = _participant_of(table, ref)
    return engine.run(lambda: _close(table, actor_id, participant_id, ref, text, correlation_id, cancel=True))


def _close(
    table: Kind,
    actor_id: int,
    participant_id: int,
    ref: str,
    reason: str,
    correlation_id: uuid.UUID,
    *,
    cancel: bool,
) -> Outcome:
    model = _MODEL[table]
    with transaction.atomic():
        # G1 (review L-4): the participant `FOR KEY SHARE` together with the actor `FOR SHARE`, ascending, so
        # the audit row's participant foreign key is a held lock, not a wait; then the request row.
        locks.lock_accounts({participant_id: locks.KEY_SHARE, actor_id: locks.SHARE}, skip_locked=False)
        actor = current_actor(actor_id, roles=_REQUESTERS if cancel else _APPROVERS)  # AUD-30
        row = _lock_row(table, ref)
        after_request_locked()
        _require_pending(row)
        if cancel and row.requested_by_id != actor.pk:
            raise ApiError(ErrorCode.FORBIDDEN, "Only the requester may cancel a request.", status=403)
        if not cancel and row.requested_by_id == actor.pk:
            raise ApiError(ErrorCode.FORBIDDEN, "You may not decide your own request.", status=403)
        state = RequestState.CANCELLED if cancel else RequestState.REJECTED
        changed = model.objects.filter(pk=row.pk, state=RequestState.PENDING_APPROVAL.value).update(
            state=state.value, decided_by=actor, decided_at=Now(), decision_reason=reason
        )
        if changed != 1:
            raise LedgerMisuse("The request was not pending under its lock.")
        row.refresh_from_db()
        _record(
            table,
            "cancelled" if cancel else "rejected",
            actor=actor,
            participant=Account.objects.get(pk=participant_id),
            row=row,
            correlation_id=correlation_id,
            reason=reason,
            previous_status=RequestState.PENDING_APPROVAL.value,
        )
        return Outcome(row, 200)


# --- The business reversal (4.6d RL-6; 4.6f RF-9, RF-13) ---------------------------------------------------

REQUEST_KEY_DB_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$", re.ASCII)  # the CHECK of `ledger_revreq`


class ReversalPending(Exception):
    """A Coin Manager's reversal request for the target entry is waiting for an Admin. `reverse_linked` does
    not post over it and does not insert beside it (`ledger_revreq_one_open` would refuse): the caller refuses
    its own operation (a direct cancel is a 409; a cascade unit is blocked and retried)."""

    def __init__(self, request_ref: str) -> None:
        super().__init__(f"The reversal request {request_ref} is waiting for a decision.")
        self.request_ref = request_ref


@dataclass(frozen=True)
class Authority:
    """Whose decision a linked reversal executes. An Admin (a direct cancel, an Admin intervention, the
    cascade of an event's cancellation: the marker's Admin) or SYSTEM (the 4.6d2 lock job, B-7; it needs the
    ledger change of handover H-c, so `reverse_linked` refuses it until that exists)."""

    kind: str
    admin_id: int | None = None

    @classmethod
    def admin(cls, admin_id: int) -> Authority:
        return cls("ADMIN", admin_id)

    @classmethod
    def system(cls) -> Authority:
        return cls("SYSTEM")


@dataclass(frozen=True)
class Reversed:
    """The reversal as the caller reports it: the request (`RV-`), the target's amount, the part recovered and
    the part that was not (FR-REG-37, LG-14), and whether an earlier request had already done it."""

    reversal_id: str
    amount: int
    recovered: int
    shortfall: int
    already_reversed: bool
    entry_ref: str


def system_authority() -> Authority:
    """Authority for SYSTEM-initiated linked reversals (`roster_lock`, ED-C19 member removal; H-c)."""
    return Authority.system()


# The RF-13 posting guard (ED-11), delegating to `event_guard` (4.6f H-3).
SETTLED_MESSAGE = event_guard.SETTLED_MESSAGE


def guard_event_not_settled(target: LedgerEntry | engine.Entry) -> None:
    """ED-11 / 4.6f RF-13 (H-3): refuse a correction of an entry whose source belongs to a SETTLED event."""
    event_guard.refuse_if_settled(target.source_type, target.source_id)


def _resolve_authority(session: engine.Session, authority: Authority) -> Account | None:
    """The authority's Admin (as stored under G1) or None for SYSTEM (4.6d2 H-c)."""
    if not isinstance(authority, Authority):
        raise LedgerMisuse("reverse_linked needs an Authority.")
    if authority.kind == "SYSTEM":
        if session.actor.kind != engine.SYSTEM or session.actor_account is not None:
            raise LedgerMisuse("A SYSTEM authority requires a SYSTEM ledger session.")
        return None
    if authority.kind != "ADMIN" or authority.admin_id is None:
        raise LedgerMisuse("An Admin authority names its Admin.")
    if (
        session.actor.kind != STAFF
        or session.actor.account_id != authority.admin_id
        or session.actor_account is None
        or session.actor_account.role != Role.ADMIN
    ):
        raise LedgerMisuse("The ledger session's actor must be the authority's Admin.")
    return session.actor_account


def _reversed_from(request: ReversalRequest, *, already: bool) -> Reversed:
    entry = LedgerEntry.objects.get(pk=request.applied_entry_id)
    return Reversed(
        reversal_id=request.ref,
        amount=entry.amount,
        recovered=abs(entry.balance_effect),
        shortfall=entry.shortfall,
        already_reversed=already,
        entry_ref=entry.ref,
    )


def _answer_open(target_id: int) -> Reversed | None:
    """The answer a target that already has an open request gets: an APPLIED request is a replay, a waiting
    one is `ReversalPending`; None when there is none. Both are answered before any insert."""
    open_request = ReversalRequest.objects.filter(
        target_entry_id=target_id,
        state__in=[RequestState.PENDING_APPROVAL.value, RequestState.APPLIED.value],
    ).first()
    if open_request is None:
        return None
    if open_request.state == RequestState.PENDING_APPROVAL.value:
        raise ReversalPending(open_request.ref)
    return _reversed_from(open_request, already=True)


def reverse_linked(
    *,
    session: engine.Session,
    target_entry_id: int,
    authority: Authority,
    reason: str,
    request_key: str,
    correlation_id: uuid.UUID,
) -> Reversed:
    """Reverse one entry on behalf of a business decision that is not itself a coin request: FR-REG-36 (2)
    (an Admin cancels a registration whose Base Coins were credited), FR-REG-43 (4.6f's unfinalisation), an
    event's cancellation (4.6d RL-6).

    It runs inside the caller's ledger session: the caller took `engine.lock()` first, with the Admin as its
    staff actor and the target's participant in `participants` (R-b), and holds its own business locks. It
    inserts an APPLIED `ReversalRequest` (the FR-ANL-11 record; requester = the Admin, `approval_required`
    false, no decider, as `ledger_revreq_state` requires of a request applied at once) and posts the
    REVERSAL through `session.reverse` (a debit-direction reversal is clamped to the available balance and
    the rest is recorded as a shortfall, LG-14: never a negative balance, FR-LDG-10).

    Idempotent and never a 500 over an open request: an APPLIED request for the target (this operation's
    own, or an Admin's through 4.4b) is a replay (`already_reversed`); a PENDING_APPROVAL one raises
    `ReversalPending`. Both are answered before the insert. `request_key` must satisfy the table's CHECK
    (`[A-Za-z0-9_-]{8,64}`; the plan's `reg-cancel:RG-...` has a colon, so callers use `reg-cancel-RG-...`).
    The only poster of a correction type stays this module (AST guard, `ledger_verify` M-3)."""
    if not connection.in_atomic_block:
        raise LedgerMisuse("reverse_linked runs inside the caller's transaction.")
    admin = _resolve_authority(session, authority)
    if not isinstance(request_key, str) or not REQUEST_KEY_DB_PATTERN.fullmatch(request_key):
        raise LedgerMisuse("A linked reversal's request key is 8 to 64 letters, digits, - or _.")
    text = _clean_text(reason, required=True)
    target = LedgerEntry.objects.filter(pk=target_entry_id).first()
    if target is None:
        raise LedgerMisuse("reverse_linked needs an existing entry.")
    if target.participant_id not in session.participants:
        raise LedgerMisuse("The target's participant is not in the ledger session.")
    guard_event_not_settled(target)  # RF-13: after G1 and G3, before the request row
    if target.type == EntryType.TOPUP_CREDIT.value:
        raise _conflict("transaction_id", "A top-up is reversed through the top-up process, not here.")
    answered = _answer_open(target.pk)
    if answered is not None:
        return answered
    obstacle = reversal_obstacle(target) or open_obstacle(target.pk)
    if obstacle:
        raise _conflict("transaction_id", OBSTACLE_MESSAGES[obstacle])
    key_filter = (
        {"requested_by__isnull": True, "request_key": request_key}
        if admin is None
        else {"requested_by_id": admin.pk, "request_key": request_key}
    )
    if ReversalRequest.objects.filter(**key_filter).exists():
        raise LedgerMisuse("A linked reversal's request key was already used for another entry.")
    version, threshold = _rule_inputs()
    new = _New(
        kind=Kind.REVERSAL,
        actor_id=None if admin is None else admin.pk,
        participant_id=target.participant_id,
        amount=target.abs_effect,
        reason=text,
        request_key=request_key,
        request_hash=_digest({"op": "reverse_linked", "transaction_id": target.ref}),
        correlation_id=correlation_id,
        target_entry_id=target.pk,
    )
    for attempt in range(keys.MAX_ATTEMPTS):
        ref = keys.new_ref(_PREFIX[Kind.REVERSAL])
        try:
            with transaction.atomic():  # the savepoint: a refused insert takes the entry back with it
                entry = _post(session, new, ref)
                row = _insert(new, ref, admin, session, version, threshold, False, entry)
        except IntegrityError as exc:
            name = constraint_of(exc)
            if name == "ledger_revreq_ref_key" and attempt + 1 < keys.MAX_ATTEMPTS:
                continue  # a reference collided: draw a new one (LG-8)
            if name == "ledger_revreq_one_open":  # not reachable under the locks; answered, never a 500
                answered = _answer_open(target.pk)
                if answered is not None:
                    return answered
            raise
        break
    _record(
        Kind.REVERSAL,
        "requested",
        actor=audit.SYSTEM if admin is None else admin,
        participant=session.accounts[target.participant_id],
        row=row,
        correlation_id=correlation_id,
        reason=text,
        previous_status="",
        entry=entry,
        extra={"cause": "linked_reversal", "link": request_key},
    )
    return Reversed(
        reversal_id=row.ref,
        amount=entry.amount,
        recovered=abs(entry.balance_effect),
        shortfall=entry.shortfall,
        already_reversed=False,
        entry_ref=entry.ref,
    )
