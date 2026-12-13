# ruff: noqa: E501
"""TEST-ONLY double of 4.6d1's `ledger.corrections.reverse_linked` (4.6f RF-9).

4.6d1 (branch `wip/4.6d1-cancellation`) builds the one business-reversal function, with `Authority`, `Reversed`
and `ReversalPending`. This branch is built before it is merged, so `apps.results.seams.available()` is false
here and the unfinalisation cannot reverse an award. The fixture `with_reverse_linked` installs this copy (the
same source text, taken from 4.6d1 at `ae6d965`, with its settled-event guard replaced by this branch's
`ledger.event_guard`) onto `corrections` for one test, so the unfinalisation's behaviour is proved against the
documented contract. **Delete this file and the fixture when 4.6d1 is merged** (the tests then run against the
real function).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from django.db import IntegrityError, connection, transaction

from apps.accounts.models import Account, Role
from apps.ledger import engine, event_guard, keys
from apps.ledger.corrections import (
    _PREFIX,
    OBSTACLE_MESSAGES,
    Kind,
    _clean_text,
    _conflict,
    _digest,
    _insert,
    _New,
    _post,
    _record,
    _rule_inputs,
    open_obstacle,
    reversal_obstacle,
)
from apps.ledger.engine import STAFF, constraint_of
from apps.ledger.errors import LedgerMisuse
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import RequestState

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


def _admin_of(session: engine.Session, authority: Authority) -> Account:
    """The authority's Admin, as stored under the session's G1 lock (AUD-30). The caller must have opened the
    session with `Actor.staff(<that Admin>, roles={ADMIN})`, so `lock()` took the Admin `FOR SHARE` in the
    same ascending pass and the audit row's actor is a held lock (R-f)."""
    if not isinstance(authority, Authority):
        raise LedgerMisuse("reverse_linked needs an Authority.")
    if authority.kind == "SYSTEM":
        raise LedgerMisuse(
            "A SYSTEM reversal needs a request with no requester (4.6c1b handover H-c); it is not built."
        )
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
    admin = _admin_of(session, authority)
    if not isinstance(request_key, str) or not REQUEST_KEY_DB_PATTERN.fullmatch(request_key):
        raise LedgerMisuse("A linked reversal's request key is 8 to 64 letters, digits, - or _.")
    text = _clean_text(reason, required=True)
    target = LedgerEntry.objects.filter(pk=target_entry_id).first()
    if target is None:
        raise LedgerMisuse("reverse_linked needs an existing entry.")
    if target.participant_id not in session.participants:
        raise LedgerMisuse("The target's participant is not in the ledger session.")
    event_guard.refuse_if_settled(target.source_type, target.source_id)  # RF-13
    answered = _answer_open(target.pk)
    if answered is not None:
        return answered
    obstacle = reversal_obstacle(target) or open_obstacle(target.pk)
    if obstacle:
        raise _conflict("transaction_id", OBSTACLE_MESSAGES[obstacle])
    if ReversalRequest.objects.filter(requested_by_id=admin.pk, request_key=request_key).exists():
        raise LedgerMisuse("A linked reversal's request key was already used for another entry.")
    version, threshold = _rule_inputs()
    new = _New(
        kind=Kind.REVERSAL,
        actor_id=admin.pk,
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
        actor=admin,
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
