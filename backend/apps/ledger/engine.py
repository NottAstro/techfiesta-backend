"""The ledger engine: the only writer of entries, holds and balances (4.4a plan section 5; FR-LDG-1).

    with transaction.atomic():
        session = engine.lock(participants=[pid], actor=engine.Actor.system())
        session.credit(participant=pid, type=EntryType.QUEST_REWARD, amount=50, source=Source("quest", "7"),
                       correlation_id=cid)

`lock()` is the transaction's G1 and G3 step (`locks.py`): the accounts, then the balance rows, then it
reads the
posting instant once (LG-10). Every posting after it is judged and written under those locks, in this order
(plan 5.2): validate, replay by key, account state, cut-off, funds, effects, insert in a savepoint, hold row,
balance, audit. Keyword-only everywhere, and never `**` (TD-49 (a)).

OD-05 (a), SD-114: a hold moves no coins; the coins leave at settlement. A release is the zero-effect
`*_RETURN`.
SD-114 (4): system payouts and staff corrections credit a SUSPENDED participant; the participant's own earning
and every spend need an ACTIVE account (`LedgerRefusal(ACCOUNT_NOT_ACTIVE)`, not an `ApiError`).
"""

from __future__ import annotations

import logging
import unicodedata
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.db.models import Q

from apps.accounts.models import Account, AccountState, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.festival.models import PlatformSettings

from . import clock, keys, locks
from .errors import IdempotencyMismatch, LedgerMisuse, LedgerRefusal, Refusal
from .models import Hold, HoldExpiryMark, LedgerEntry
from .sources import Source
from .types import (
    RELEASE_TYPE,
    SETTLE_TYPE,
    TYPE_TABLE,
    Direction,
    EntryType,
    Group,
    HoldKind,
    HoldState,
    Mode,
    TypeSpec,
)

logger = logging.getLogger(__name__)

MIN_AMOUNT = 1
MAX_AMOUNT = 1_000_000_000
MAX_REASON_LENGTH = 2000
_REASON_WHITESPACE = frozenset({"\n", "\t", "\r"})
_ALLOWED_FORMAT = frozenset({"‌", "‍"})  # zero-width non-joiner and joiner
SYSTEM, PARTICIPANT, STAFF = "SYSTEM", "PARTICIPANT", "STAFF"
# 4.11b (plan A-2): the participant sees an entry's reason in their history (SD-116), so an EXPIRY carries a
# fixed text; an Admin's free-text reason stays on the run and in the audit row.
EXPIRY_REASON = "Coins expired under the festival's coin expiry."
EXPIRY_AFTER_REASON = "Coins released from a hold after an expiry were expired with it."


# --- Actors, results ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Actor:
    kind: str
    account_id: int | None = None
    roles: frozenset[str] = frozenset()

    @classmethod
    def system(cls) -> Actor:
        return cls(SYSTEM)

    @classmethod
    def participant(cls, account_id: int) -> Actor:
        return cls(PARTICIPANT, account_id)

    @classmethod
    def staff(cls, account_id: int, *, roles: Collection[str]) -> Actor:
        return cls(STAFF, account_id, frozenset(roles))


@dataclass(frozen=True)
class Entry:
    """One posted entry. `replayed` is True when the key already existed and nothing was written
    (FR-LDG-6)."""

    id: int
    ref: str
    participant_id: int
    seq: int
    type: str
    amount: int
    shortfall: int
    balance_effect: int
    held_effect: int
    balance_after: int
    held_after: int
    linked_entry_id: int | None
    direction: str | None
    source_type: str
    source_id: str
    idempotency_key: str
    created_at: datetime
    replayed: bool = False


@dataclass(frozen=True)
class HoldInfo:
    id: int
    ref: str
    participant_id: int
    kind: str
    amount: int
    state: str
    hold_entry_id: int
    resolution_entry_id: int | None
    source_type: str
    source_id: str
    expires_at: datetime | None
    created_at: datetime
    resolved_at: datetime | None
    replayed: bool = False


def _entry(row: LedgerEntry, *, replayed: bool = False) -> Entry:
    return Entry(
        id=row.pk,
        ref=row.ref,
        participant_id=row.participant_id,
        seq=row.seq,
        type=row.type,
        amount=row.amount,
        shortfall=row.shortfall,
        balance_effect=row.balance_effect,
        held_effect=row.held_effect,
        balance_after=row.balance_after,
        held_after=row.held_after,
        linked_entry_id=row.linked_entry_id,
        direction=row.direction,
        source_type=row.source_type,
        source_id=row.source_id,
        idempotency_key=row.idempotency_key,
        created_at=row.created_at,
        replayed=replayed,
    )


def _hold(row: Hold, *, replayed: bool = False) -> HoldInfo:
    return HoldInfo(
        id=row.pk,
        ref=row.ref,
        participant_id=row.participant_id,
        kind=row.kind,
        amount=row.amount,
        state=row.state,
        hold_entry_id=row.hold_entry_id,
        resolution_entry_id=row.resolution_entry_id,
        source_type=row.source_type,
        source_id=row.source_id,
        expires_at=row.expires_at,
        created_at=row.created_at,
        resolved_at=row.resolved_at,
        replayed=replayed,
    )


# --- Hooks (tests replace them) -----------------------------------------------------------------------------


def fault_point(name: str) -> None:
    """Called inside a posting's savepoint after `entry_inserted`, `hold_written` and `balance_updated`. A
    no-op; the atomicity tests make it raise (AT-PAY-09)."""


def _find_by_key(key: str) -> LedgerEntry | None:
    """The pre-check of plan 5.2 step 3: an optimisation. `ledger_entry_idempotency_key` is the guarantee, and
    the tests bypass this function to prove it."""
    return LedgerEntry.objects.filter(idempotency_key=key).first()


def _read_by_key(key: str) -> LedgerEntry:
    entry = LedgerEntry.objects.filter(idempotency_key=key).first()
    if entry is None:
        raise LedgerMisuse("A unique violation on the idempotency key found no entry.")
    return entry


def constraint_of(exc: BaseException) -> str:
    """The name of the database constraint an IntegrityError violated ("" when unknown)."""
    diag = getattr(exc.__cause__, "diag", None)
    return getattr(diag, "constraint_name", None) or ""


# --- Locking ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Settings:
    version: int
    coin_expiry_at: datetime | None
    hold_minutes: int


def _read_settings() -> _Settings:
    """The unlocked stamp (4.1 S-4): version and values from one statement, never locked by the ledger."""
    row = PlatformSettings.objects.values("version", "coin_expiry_at", "redemption_hold_expiry_minutes").get(
        pk=1
    )
    return _Settings(row["version"], row["coin_expiry_at"], row["redemption_hold_expiry_minutes"])


def lock(
    *,
    participants: Collection[int],
    actor: Actor,
    skip_locked: bool = False,
    held_for_update: Collection[int] = (),
) -> Session | None:
    """G1 then G3 for every participant a posting names, then the posting instant.

    One call per atomic block (H-1). `actor` is locked in the same ascending pass (a staff actor `FOR
    SHARE` and
    re-read as stored now, AUD-30; a participant actor `FOR KEY SHARE`), so the caller never locks it first.
    `held_for_update` names accounts the caller already holds `FOR UPDATE` at G1 (for example a referral
    reward
    during signup): they are not locked again, and the caller keeps its own ascending order. With
    `skip_locked`
    the call returns None, without waiting, when any account or balance row is busy or absent.
    """
    locks.in_transaction()
    ids = sorted({pid for pid in participants})
    if not ids or any(isinstance(pid, bool) or not isinstance(pid, int) or pid < 1 for pid in ids):
        raise LedgerMisuse("lock() needs one or more participant ids.")
    if not isinstance(actor, Actor) or actor.kind not in (SYSTEM, PARTICIPANT, STAFF):
        raise LedgerMisuse("lock() needs an Actor.")
    if actor.kind == PARTICIPANT and actor.account_id not in ids:
        raise LedgerMisuse("A participant actor may only post for itself.")
    if actor.kind == STAFF and (actor.account_id is None or actor.account_id in ids):
        raise LedgerMisuse("A staff actor is not a participant.")
    path = locks.current_path()
    locks.refuse_nested(path)

    modes = dict.fromkeys(ids, locks.KEY_SHARE)
    if actor.kind == STAFF:
        modes[actor.account_id] = locks.SHARE  # E-32, AUD-30
    for pid in held_for_update:
        modes.pop(pid, None)
    found = locks.lock_accounts(modes, skip_locked=skip_locked)
    if skip_locked and len(found) != len(modes):
        return None
    if not locks.lock_balances(ids, skip_locked=skip_locked):
        return None
    locks.after_balances_locked()

    accounts = {account.pk: account for account in Account.objects.filter(pk__in=ids)}
    for pid in ids:
        account = accounts.get(pid)
        if account is None or account.role != Role.PARTICIPANT:
            raise LedgerMisuse("Only existing PARTICIPANT accounts hold a coin balance.")
    actor_account = None
    if actor.kind == STAFF:
        actor_account = current_actor(actor.account_id, roles=actor.roles)  # 403 FORBIDDEN, as stored now
    session = Session(
        participants=tuple(ids),
        actor=actor,
        actor_account=actor_account,
        accounts=accounts,
        instant=clock.posting_instant(),
        path=path,
    )
    locks.remember(path)
    return session


def lock_for_hold(
    *, hold_id: int, actor: Actor, skip_locked: bool = False
) -> tuple[Session, HoldInfo] | None:
    """`lock()` for the hold's participant, then the hold row `FOR NO KEY UPDATE` (G12). With `skip_locked`
    returns None, without waiting, when anything is busy."""
    locks.in_transaction()
    row = Hold.objects.filter(pk=hold_id).values_list("participant_id", flat=True).first()  # immutable
    if row is None:
        raise LedgerRefusal(Refusal.UNKNOWN_HOLD, message="There is no such hold.")
    session = lock(participants=[row], actor=actor, skip_locked=skip_locked)
    if session is None:
        return None
    hold = session.lock_hold(hold_id, skip_locked=skip_locked)
    if hold is None:
        return None
    return session, hold


def run[T](fn: Callable[[], T]) -> T:
    """`retry_on_conflict` around one business transaction (TD-22; idempotent-only, see
    `core/db/retry.py`)."""
    return retry_on_conflict(fn)


# --- Reasons ------------------------------------------------------------------------------------------------


def _forbidden(ch: str) -> bool:
    if ch in _REASON_WHITESPACE or ch in _ALLOWED_FORMAT:
        return False
    return unicodedata.category(ch).startswith("C")


def _clean_reason(raw: Any, *, required: bool) -> str:
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise LedgerRefusal(Refusal.INVALID_REASON, field="reason", message="Must be text.")
    value = raw.strip()
    if len(value) > MAX_REASON_LENGTH:
        raise LedgerRefusal(
            Refusal.INVALID_REASON, field="reason", message=f"At most {MAX_REASON_LENGTH} characters."
        )
    if any(_forbidden(ch) for ch in value):
        raise LedgerRefusal(
            Refusal.INVALID_REASON, field="reason", message="Must not contain control characters."
        )
    if required and not value:
        raise LedgerRefusal(Refusal.INVALID_REASON, field="reason", message="A reason is required.")
    return value


def _check_amount(amount: Any) -> int:
    if type(amount) is not int:  # not bool, float, Decimal or str
        raise LedgerMisuse("The amount must be an int.")
    if not MIN_AMOUNT <= amount <= MAX_AMOUNT:
        raise LedgerMisuse(f"The amount must be from {MIN_AMOUNT} to {MAX_AMOUNT}.")
    return amount


# --- One posting --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Ctx:
    participant: int
    type: EntryType
    spec: TypeSpec
    amount: int
    source: Source
    key: str
    reason: str
    correlation_id: uuid.UUID


@dataclass(frozen=True)
class _State:
    balance: int
    held: int
    last_seq: int | None

    @property
    def available(self) -> int:
        return self.balance - self.held


@dataclass(frozen=True)
class _Effects:
    balance: int = 0
    held: int = 0
    shortfall: int = 0


class Session:
    """The locks of one `lock()` call, bound to its atomic block. Postings are made through it."""

    def __init__(
        self,
        *,
        participants: tuple[int, ...],
        actor: Actor,
        actor_account: Account | None,
        accounts: dict[int, Account],
        instant: datetime,
        path: tuple,
    ) -> None:
        self.participants = participants
        self.actor = actor
        self.actor_account = actor_account
        self.accounts = accounts
        self.instant = instant
        self._path = path

    # -- guards ------------------------------------------------------------------------------------------

    def _live(self) -> None:
        locks.in_transaction()
        if not locks.is_live(self._path):
            raise LedgerMisuse("This session's atomic block has ended; call lock() again.")

    def _participant(self, participant: int) -> int:
        if participant not in self.participants:
            raise LedgerMisuse("The participant was not passed to lock().")
        return participant

    def _type(self, entry_type: Any, modes: set[Mode]) -> tuple[EntryType, TypeSpec]:
        try:
            entry_type = EntryType(entry_type)
        except ValueError:
            raise LedgerMisuse(f"Unknown entry type {entry_type!r}.") from None
        spec = TYPE_TABLE[entry_type]
        if spec.mode not in modes:
            raise LedgerMisuse(f"{entry_type} cannot be posted through this call.")
        return entry_type, spec

    def _begin(
        self,
        *,
        participant: int,
        entry_type: EntryType,
        spec: TypeSpec,
        amount: Any,
        source: Source,
        key_source: Source | None,
        reason: Any,
        correlation_id: uuid.UUID,
    ) -> _Ctx:
        self._live()
        self._participant(participant)
        if not isinstance(source, Source):
            raise LedgerMisuse("source must be a Source.")
        if not isinstance(correlation_id, uuid.UUID):
            raise LedgerMisuse("correlation_id must be a UUID.")
        amount = _check_amount(amount)
        if self.actor.kind == PARTICIPANT:
            if spec.group == Group.CORRECTION:
                raise LedgerMisuse("A participant cannot post a correction.")
            if spec.group == Group.OTHER and spec.mode in (Mode.CREDIT, Mode.ZERO):  # L-8
                raise LedgerMisuse("A participant cannot post a top-up or a zero-effect entry for itself.")
            if self.actor.account_id != participant:
                raise LedgerMisuse("A participant actor may only post for itself.")
        key = keys.build(entry_type.value, key_source or source, participant)
        return _Ctx(
            participant=participant,
            type=entry_type,
            spec=spec,
            amount=amount,
            source=source,
            key=key,
            reason=_clean_reason(reason, required=spec.reason_required),
            correlation_id=correlation_id,
        )

    def _state(self, participant: int) -> _State:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT balance, held, last_seq FROM ledger_balance WHERE participant_id = %s", [participant]
            )
            row = cursor.fetchone()
        if row is None:
            raise LedgerMisuse("The balance row is missing; lock() creates it.")
        return _State(*row)

    # -- the rules ---------------------------------------------------------------------------------------

    def _check_account_and_cutoff(self, ctx: _Ctx, settings: _Settings) -> None:
        """Plan 5.2 steps 4 and 5 (SD-114 (2), SD-115; OQ-3). The own-earning types and every spend need an
        ACTIVE account whoever posts them, in every other state alike (PENDING_OTP, PENDING_APPROVAL,
        REJECTED,
        SUSPENDED); payouts and corrections do not. Only a new spend meets the cut-off."""
        spend = ctx.spec.group == Group.SPEND
        own_earning = ctx.spec.group == Group.OWN_EARN  # SD-115: by type, whoever posts it
        if (spend or own_earning) and self.accounts[ctx.participant].state != AccountState.ACTIVE:
            raise LedgerRefusal(
                Refusal.ACCOUNT_NOT_ACTIVE, message="The participant's account is not active."
            )
        if spend and settings.coin_expiry_at is not None and self.instant >= settings.coin_expiry_at:
            raise LedgerRefusal(Refusal.COIN_SPENDING_CLOSED, message="Coin spending has closed.")

    @staticmethod
    def _need_funds(state: _State, amount: int) -> None:
        if amount > state.available:
            raise LedgerRefusal(
                Refusal.INSUFFICIENT_COINS, field="amount", message="Not enough available coins."
            )

    # -- replay (FR-LDG-5, 6) ----------------------------------------------------------------------------

    def _replay(
        self, ctx: _Ctx, existing: LedgerEntry | None, *, linked: int | None, direction: str | None
    ) -> LedgerEntry | None:
        if existing is None:
            return None
        same = (
            existing.participant_id == ctx.participant
            and existing.type == ctx.type.value
            and existing.amount == ctx.amount
            and existing.source_type == ctx.source.type
            and existing.source_id == ctx.source.id
            and existing.linked_entry_id == linked
            and existing.direction == direction
        )
        if not same:
            logger.error("Idempotency key %s was replayed with different content.", ctx.key)
            raise IdempotencyMismatch(ctx.key)
        return existing

    # -- the write (plan 5.2 steps 7 to 11) --------------------------------------------------------------

    def _write(
        self,
        ctx: _Ctx,
        state: _State,
        settings: _Settings,
        effects: _Effects,
        *,
        direction: str | None = None,
        linked: int | None = None,
        reverses: int | None = None,
        new_hold: HoldKind | None = None,
        resolve: HoldInfo | None = None,
        audit_hold: HoldInfo | None = None,
    ) -> tuple[Entry, HoldInfo | None]:
        seq = (state.last_seq or 0) + 1
        balance_after = state.balance + effects.balance
        held_after = state.held + effects.held
        actor_id = None if self.actor.kind == SYSTEM else self.actor.account_id
        expires_at = None
        if new_hold == HoldKind.REDEMPTION:
            expires_at = self.instant + timedelta(minutes=settings.hold_minutes)
        created_hold: Hold | None = None
        resolved_state = None
        if resolve is not None:
            resolved_state = (
                HoldState.SETTLED if TYPE_TABLE[ctx.type].mode == Mode.SETTLE else HoldState.RELEASED
            )

        row: LedgerEntry | None = None
        for attempt in range(keys.MAX_ATTEMPTS):
            try:
                with transaction.atomic():  # the savepoint: a refused insert leaves the transaction usable
                    row = LedgerEntry.objects.create(
                        ref=keys.new_ref(keys.ENTRY_PREFIX),
                        participant_id=ctx.participant,
                        seq=seq,
                        prev_seq=state.last_seq,
                        type=ctx.type.value,
                        direction=direction,
                        amount=ctx.amount,
                        shortfall=effects.shortfall,
                        balance_effect=effects.balance,
                        held_effect=effects.held,
                        abs_effect=abs(effects.balance),
                        balance_after=balance_after,
                        held_after=held_after,
                        prev_balance_after=None if state.last_seq is None else state.balance,
                        prev_held_after=None if state.last_seq is None else state.held,
                        idempotency_key=ctx.key,
                        correlation_id=ctx.correlation_id,
                        source_type=ctx.source.type,
                        source_id=ctx.source.id,
                        actor_type=self.actor.kind,
                        actor_id=actor_id,
                        reason=ctx.reason,
                        linked_entry_id=linked,
                        reverses_id=reverses,
                        settings_version_id=settings.version,
                        created_at=self.instant,
                    )
                    fault_point("entry_inserted")
                    if new_hold is not None:
                        created_hold = Hold.objects.create(
                            ref=keys.new_ref(keys.HOLD_PREFIX),
                            participant_id=ctx.participant,
                            kind=new_hold.value,
                            amount=ctx.amount,
                            state=HoldState.ACTIVE.value,
                            hold_entry_id=row.pk,
                            source_type=ctx.source.type,
                            source_id=ctx.source.id,
                            expires_at=expires_at,
                            created_at=self.instant,
                        )
                    elif resolve is not None:
                        changed = Hold.objects.filter(pk=resolve.id, state=HoldState.ACTIVE.value).update(
                            state=resolved_state.value, resolution_entry_id=row.pk, resolved_at=self.instant
                        )
                        if changed != 1:
                            raise LedgerMisuse("The hold was not ACTIVE under its lock.")
                    fault_point("hold_written")
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "UPDATE ledger_balance SET balance = %s, held = %s, last_seq = %s, "
                            "updated_at = %s WHERE participant_id = %s",
                            [balance_after, held_after, seq, self.instant, ctx.participant],
                        )
                        if cursor.rowcount != 1:
                            raise LedgerMisuse("The balance row was not updated.")
                    fault_point("balance_updated")
                break
            except IntegrityError as exc:
                name = constraint_of(exc)
                if (
                    name in ("ledger_entry_ref_key", "ledger_hold_ref_key")
                    and attempt + 1 < keys.MAX_ATTEMPTS
                ):
                    continue  # a reference collided: draw new ones (LG-8)
                if name == "ledger_entry_idempotency_key":
                    # The database, not the pre-check, is the guarantee (FR-LDG-5): converge on the original.
                    existing = self._replay(ctx, _read_by_key(ctx.key), linked=linked, direction=direction)
                    return _entry(existing, replayed=True), self._hold_of(existing, replayed=True)
                raise
        assert row is not None  # noqa: S101  (the loop either broke after an insert or raised)

        self._audit(ctx, row, created_hold or resolve or audit_hold, settings)
        hold_result = _hold(created_hold) if created_hold is not None else None
        return _entry(row), hold_result

    @staticmethod
    def _hold_of(entry: LedgerEntry, *, replayed: bool) -> HoldInfo | None:
        hold = Hold.objects.filter(hold_entry_id=entry.pk).first()
        return None if hold is None else _hold(hold, replayed=replayed)

    def _audit_actor(self):
        if self.actor.kind == SYSTEM:
            return audit.SYSTEM
        if self.actor.kind == STAFF:
            return self.actor_account
        return self.accounts[self.actor.account_id]

    def _audit(self, ctx: _Ctx, row: LedgerEntry, hold: Hold | HoldInfo | None, settings: _Settings) -> None:
        """One `coins.entry_written` row per new entry, in the same transaction, with the same correlation id
        (LG-20, FR-AUD-1). A replay writes none. No personal value, no credential-like key (SD-88)."""
        linked_ref = ""
        if row.linked_entry_id is not None:
            linked_ref = (
                LedgerEntry.objects.filter(pk=row.linked_entry_id).values_list("ref", flat=True).first()
            )
        audit.record(
            AuditAction.COINS_ENTRY_WRITTEN,
            actor=self._audit_actor(),
            correlation_id=ctx.correlation_id,
            participant=self.accounts[ctx.participant],
            target=("ledger_entry", row.ref),
            reason=ctx.reason,
            metadata={
                "transaction_id": row.ref,
                "type": row.type,
                "amount": row.amount,
                "balance_change": row.balance_effect,
                "balance_after": row.balance_after,
                "held_after": row.held_after,
                "shortfall": row.shortfall,
                "hold": "" if hold is None else hold.ref,
                "linked_transaction_id": linked_ref,
                "source_type": row.source_type,
                "source_id": row.source_id,
                "settings_version": settings.version,
            },
        )

    # -- public postings ---------------------------------------------------------------------------------

    def _simple(
        self,
        modes: set[Mode],
        *,
        participant: int,
        type: EntryType,  # noqa: A002
        amount: int,
        source: Source,
        correlation_id: uuid.UUID,
        reason: str,
    ) -> Entry:
        entry_type, spec = self._type(type, modes)
        if spec.link_required:  # 4.10 PR-14: a link-required credit (PREDICTION_BONUS) has its own posting
            raise LedgerMisuse(f"{entry_type} needs a link; use its own posting call.")
        ctx = self._begin(
            participant=participant,
            entry_type=entry_type,
            spec=spec,
            amount=amount,
            source=source,
            key_source=None,
            reason=reason,
            correlation_id=correlation_id,
        )
        existing = self._replay(ctx, _find_by_key(ctx.key), linked=None, direction=None)
        if existing is not None:
            return _entry(existing, replayed=True)
        settings = _read_settings()
        self._check_account_and_cutoff(ctx, settings)
        state = self._state(participant)
        if spec.mode == Mode.CREDIT:
            effects = _Effects(balance=ctx.amount)
        elif spec.mode == Mode.DEBIT:
            self._need_funds(state, ctx.amount)
            effects = _Effects(balance=-ctx.amount)
        else:  # Mode.ZERO
            effects = _Effects()
        entry, _ = self._write(ctx, state, settings, effects)
        return entry

    def credit(
        self,
        *,
        participant: int,
        type: EntryType,  # noqa: A002
        amount: int,
        source: Source,
        correlation_id: uuid.UUID,
        reason: str = "",
    ) -> Entry:
        return self._simple(
            {Mode.CREDIT},
            participant=participant,
            type=type,
            amount=amount,
            source=source,
            correlation_id=correlation_id,
            reason=reason,
        )

    def debit(
        self,
        *,
        participant: int,
        type: EntryType,  # noqa: A002
        amount: int,
        source: Source,
        correlation_id: uuid.UUID,
        reason: str = "",
    ) -> Entry:
        return self._simple(
            {Mode.DEBIT},
            participant=participant,
            type=type,
            amount=amount,
            source=source,
            correlation_id=correlation_id,
            reason=reason,
        )

    def note(
        self,
        *,
        participant: int,
        type: EntryType,  # noqa: A002
        amount: int,
        source: Source,
        correlation_id: uuid.UUID,
    ) -> Entry:
        """A zero-effect entry (OQ-2): TOPUP_PENDING or VENDOR_SETTLEMENT."""
        return self._simple(
            {Mode.ZERO},
            participant=participant,
            type=type,
            amount=amount,
            source=source,
            correlation_id=correlation_id,
            reason="",
        )

    def hold(
        self,
        *,
        participant: int,
        kind: HoldKind,
        amount: int,
        source: Source,
        correlation_id: uuid.UUID,
    ) -> HoldInfo:
        try:
            kind = HoldKind(kind)
        except ValueError:
            raise LedgerMisuse(f"Unknown hold kind {kind!r}.") from None
        entry_type = EntryType.PREDICTION_HOLD if kind == HoldKind.PREDICTION else EntryType.REDEMPTION_HOLD
        entry_type, spec = self._type(entry_type, {Mode.HOLD})
        ctx = self._begin(
            participant=participant,
            entry_type=entry_type,
            spec=spec,
            amount=amount,
            source=source,
            key_source=None,
            reason="",
            correlation_id=correlation_id,
        )
        existing = self._replay(ctx, _find_by_key(ctx.key), linked=None, direction=None)
        if existing is not None:
            return self._hold_of(existing, replayed=True)  # the hold row always exists for a hold entry
        settings = _read_settings()
        self._check_account_and_cutoff(ctx, settings)
        state = self._state(participant)
        self._need_funds(state, ctx.amount)
        _, hold = self._write(ctx, state, settings, _Effects(held=ctx.amount), new_hold=kind)
        return hold

    def lock_hold(self, hold_id: int, *, skip_locked: bool = False) -> HoldInfo | None:
        """The hold row `FOR NO KEY UPDATE`, read after the lock. Only a hold of a locked participant."""
        self._live()
        if not locks.lock_hold(hold_id, skip_locked=skip_locked):
            if skip_locked:
                return None
            raise LedgerRefusal(Refusal.UNKNOWN_HOLD, message="There is no such hold.")
        hold = Hold.objects.get(pk=hold_id)
        self._participant(hold.participant_id)
        return _hold(hold)

    def _resolve(self, hold_id: int, *, settle: bool, correlation_id: uuid.UUID) -> Entry:
        self._live()
        hold = self.lock_hold(hold_id)
        kind = HoldKind(hold.kind)
        entry_type = SETTLE_TYPE[kind] if settle else RELEASE_TYPE[kind]
        entry_type, spec = self._type(entry_type, {Mode.SETTLE if settle else Mode.RELEASE})
        ctx = self._begin(
            participant=hold.participant_id,
            entry_type=entry_type,
            spec=spec,
            amount=hold.amount,
            source=Source(hold.source_type, hold.source_id),
            key_source=Source("hold", str(hold.id)),
            reason="",
            correlation_id=correlation_id,
        )
        existing = self._replay(ctx, _find_by_key(ctx.key), linked=hold.hold_entry_id, direction=None)
        if existing is not None:
            return _entry(existing, replayed=True)
        if hold.state != HoldState.ACTIVE.value:  # settled or released already (Lows)
            raise LedgerRefusal(Refusal.HOLD_NOT_ACTIVE, message="The hold is no longer active.")
        if settle and hold.expires_at is not None and hold.expires_at <= self.instant:
            raise LedgerRefusal(Refusal.HOLD_EXPIRED, message="The hold has expired.")  # M-4
        settings = _read_settings()
        state = self._state(ctx.participant)
        effects = _Effects(balance=-ctx.amount, held=-ctx.amount) if settle else _Effects(held=-ctx.amount)
        entry, _ = self._write(ctx, state, settings, effects, linked=hold.hold_entry_id, resolve=hold)
        if not settle:
            self._expire_after(entry, [hold.id], correlation_id, settings)  # ED-12: spared coins come due now
        return entry

    def settle(self, *, hold_id: int, correlation_id: uuid.UUID) -> Entry:
        """PREDICTION_LOSS or REDEMPTION_DEBIT: the held coins leave the balance (OD-05 (a))."""
        return self._resolve(hold_id, settle=True, correlation_id=correlation_id)

    def release(self, *, hold_id: int, correlation_id: uuid.UUID) -> Entry:
        """PREDICTION_RETURN or REDEMPTION_RETURN: the hold ends and moves no coins."""
        return self._resolve(hold_id, settle=False, correlation_id=correlation_id)

    def bonus(self, *, hold_id: int, amount: int, correlation_id: uuid.UUID) -> Entry:
        """`PREDICTION_BONUS` for a released PREDICTION hold (4.10 PR-14, FR-PRD-16): a credit linked to the
        hold's entry, keyed by the hold (`PREDICTION_BONUS:hold:<id>:<participant>`), so one hold has at most
        one bonus (`ledger_entry_one_bonus` is the guarantee). It is a MINTING path (4.10 review M-4): SYSTEM
        only, and an AST guard confines its callers to `predictions/settlement.py`. A payout, so it is judged
        by no account-state or cut-off rule (SD-115, SD-114 (2)). The hold must already be RELEASED."""
        self._live()
        if self.actor.kind != SYSTEM:
            raise LedgerMisuse("A prediction bonus is posted by the SYSTEM actor only.")
        hold = self.lock_hold(hold_id)
        if hold.kind != HoldKind.PREDICTION.value:
            raise LedgerMisuse("A bonus follows a PREDICTION hold.")
        entry_type, spec = self._type(EntryType.PREDICTION_BONUS, {Mode.CREDIT})
        ctx = self._begin(
            participant=hold.participant_id,
            entry_type=entry_type,
            spec=spec,
            amount=amount,
            source=Source(hold.source_type, hold.source_id),
            key_source=Source("hold", str(hold.id)),
            reason="",
            correlation_id=correlation_id,
        )
        existing = self._replay(ctx, _find_by_key(ctx.key), linked=hold.hold_entry_id, direction=None)
        if existing is not None:
            return _entry(existing, replayed=True)
        if hold.state != HoldState.RELEASED.value:
            raise LedgerMisuse("A bonus follows the release of the hold; this hold is not RELEASED.")
        settings = _read_settings()
        state = self._state(ctx.participant)
        entry, _ = self._write(
            ctx, state, settings, _Effects(balance=ctx.amount), linked=hold.hold_entry_id, audit_hold=hold
        )
        self._expire_after(entry, self._bonus_holds(hold, correlation_id), correlation_id, settings)  # ED-12
        return entry

    def expire_available(self, *, participant: int, run_ref: str, correlation_id: uuid.UUID) -> Entry | None:
        """4.11b (ED-12, FR-TOP-18): the sweep's `EXPIRY` for one participant: the balance MINUS ACTIVE holds
        (held coins are left for their holds; a later release is expired by `_expire_after`). SYSTEM
        only, keyed
        `EXPIRY:expiry_run:<run ref>:<participant>`, so a rerun of the run writes nothing twice. Returns None
        when nothing is available (an entry's amount is at least 1); a replay returns the original entry."""
        self._live()
        if self.actor.kind != SYSTEM:
            raise LedgerMisuse("An expiry is posted by the SYSTEM actor only.")
        self._participant(participant)
        source = Source("expiry_run", run_ref)
        existing = _find_by_key(keys.build(EntryType.EXPIRY.value, source, participant))
        if existing is not None:
            return _entry(existing, replayed=True)
        state = self._state(participant)
        if state.available < MIN_AMOUNT:
            return None
        entry_type, spec = self._type(EntryType.EXPIRY, {Mode.DEBIT})
        ctx = self._begin(
            participant=participant,
            entry_type=entry_type,
            spec=spec,
            amount=state.available,
            source=source,
            key_source=None,
            reason=EXPIRY_REASON,
            correlation_id=correlation_id,
        )
        entry, _ = self._write(ctx, state, _read_settings(), _Effects(balance=-ctx.amount))
        return entry

    def _bonus_holds(self, anchor: HoldInfo, correlation_id: uuid.UUID) -> list[int]:
        """L-6: a bonus is linked to its anchor hold but pays for every winning stake of the
        resolution, so every
        hold of the participant released under the same correlation id is considered with the
        anchor. Rule: the
        bonus is expired when ANY of them was marked (a stake placed before a sweep must not launder the bonus
        that follows it)."""
        others = Hold.objects.filter(
            participant_id=anchor.participant_id,
            resolution_entry__correlation_id=correlation_id,
            kind=HoldKind.PREDICTION.value,
        ).values_list("id", flat=True)
        return [anchor.id, *others]

    @staticmethod
    def _marked(hold_ids: list[int], settings: _Settings) -> bool:
        """H-1 (ED-C24): a mark counts only if its run was not SUPERSEDED, and a GLOBAL run's mark
        only while the
        `coin_expiry_at` in force is not later than the run's own `expiry_at` (after an extension nobody is
        debited again); a COHORT run's mark always counts."""
        counts = Q(run__kind="COHORT")
        if settings.coin_expiry_at is not None:
            counts |= Q(run__expiry_at__gte=settings.coin_expiry_at)
        return (
            HoldExpiryMark.objects.filter(hold_id__in=hold_ids)
            .exclude(run__state="SUPERSEDED")
            .filter(counts)
            .exists()
        )

    def _expire_after(
        self, released: Entry, hold_ids: list[int], correlation_id: uuid.UUID, settings: _Settings
    ) -> Entry | None:
        """ED-12: a release, stock return or bonus from a hold that was ACTIVE at a sweep triggers one linked
        `EXPIRY` of min(amount, available), keyed `EXPIRY:after:<entry>`, in this transaction and under this
        lock. Posted as SYSTEM whoever posted the release. Nothing when no hold has a counting mark (H-1) or
        nothing is available; a staff correction never reaches here, so it is not re-expired."""
        if released.replayed or not self._marked(hold_ids, settings):
            return None
        state = self._state(released.participant_id)
        amount = min(released.amount, state.available)
        if amount < MIN_AMOUNT:
            return None
        system = Session(
            participants=self.participants,
            actor=Actor.system(),
            actor_account=None,
            accounts=self.accounts,
            instant=self.instant,
            path=self._path,
        )
        entry_type, spec = system._type(EntryType.EXPIRY, {Mode.DEBIT})
        ctx = system._begin(
            participant=released.participant_id,
            entry_type=entry_type,
            spec=spec,
            amount=amount,
            source=Source("after", str(released.id)),
            key_source=None,
            reason=EXPIRY_AFTER_REASON,
            correlation_id=correlation_id,
        )
        entry, _ = system._write(
            ctx,
            state,
            settings,
            _Effects(balance=-amount),
            linked=released.id,
            audit_hold=Hold.objects.filter(pk=hold_ids[0]).first(),
        )
        return entry

    def reverse(
        self,
        *,
        entry_id: int,
        correlation_id: uuid.UUID,
        reason: str,
        type: EntryType = EntryType.REVERSAL,  # noqa: A002
    ) -> Entry:
        """Reverse one entry by an equal and opposite one (M-5: the amount is the target's absolute balance
        effect). A debit direction recovers at most the available balance and records the rest as a shortfall
        (LG-14); it never touches coins under hold."""
        self._live()
        entry_type, spec = self._type(type, {Mode.EITHER, Mode.CLAMPED})
        if entry_type == EntryType.ADJUSTMENT:
            raise LedgerMisuse("Use adjust() for an ADJUSTMENT.")
        target = LedgerEntry.objects.filter(pk=entry_id).first()
        if target is None:
            raise LedgerRefusal(Refusal.NOT_REVERSIBLE, message="There is no such transaction.")
        if (
            target.type == EntryType.REVERSAL.value
        ):  # a TOPUP_REVERSAL can be reversed (M-5), a REVERSAL cannot
            raise LedgerRefusal(Refusal.NOT_REVERSIBLE, message="A reversal cannot be reversed.")
        if entry_type == EntryType.TOPUP_REVERSAL and target.type != EntryType.TOPUP_CREDIT.value:
            raise LedgerRefusal(Refusal.NOT_REVERSIBLE, message="Only a top-up credit has a top-up reversal.")
        if target.balance_effect == 0:
            raise LedgerRefusal(Refusal.NOT_REVERSIBLE, message="That transaction moved no coins.")
        participant = self._participant(target.participant_id)
        source = Source("entry", str(target.pk))
        ctx = self._begin(
            participant=participant,
            entry_type=entry_type,
            spec=spec,
            amount=target.abs_effect,
            source=source,
            key_source=source,
            reason=reason,
            correlation_id=correlation_id,
        )
        direction = None
        if entry_type == EntryType.REVERSAL:
            direction = Direction.DEBIT.value if target.balance_effect > 0 else Direction.CREDIT.value
        existing = self._replay(ctx, _find_by_key(ctx.key), linked=target.pk, direction=direction)
        if existing is not None:
            return _entry(existing, replayed=True)
        if LedgerEntry.objects.filter(
            linked_entry_id=target.pk, type__in=[EntryType.REVERSAL.value, EntryType.TOPUP_REVERSAL.value]
        ).exists():
            raise LedgerRefusal(Refusal.ALREADY_REVERSED, message="That transaction was already reversed.")
        settings = _read_settings()
        state = self._state(participant)
        if direction == Direction.CREDIT.value:
            effects = _Effects(balance=ctx.amount)
        else:  # a debit direction, clamped to the available balance (LG-14)
            recovered = min(ctx.amount, state.available)
            effects = _Effects(balance=-recovered, shortfall=ctx.amount - recovered)
        entry, _ = self._write(
            ctx, state, settings, effects, direction=direction, linked=target.pk, reverses=target.pk
        )
        return entry

    def adjust(
        self,
        *,
        participant: int,
        direction: Direction,
        amount: int,
        linked_entry_id: int,
        source: Source,
        correlation_id: uuid.UUID,
        reason: str,
    ) -> Entry:
        """A staff adjustment that links an earlier entry. `source` names the business event (M-6): the key
        derives from it, so two equal adjustments with different sources both post and a replay does not."""
        entry_type, spec = self._type(EntryType.ADJUSTMENT, {Mode.EITHER})
        try:
            direction = Direction(direction)
        except ValueError:
            raise LedgerMisuse(f"Unknown direction {direction!r}.") from None
        ctx = self._begin(
            participant=participant,
            entry_type=entry_type,
            spec=spec,
            amount=amount,
            source=source,
            key_source=None,
            reason=reason,
            correlation_id=correlation_id,
        )
        if not LedgerEntry.objects.filter(pk=linked_entry_id, participant_id=participant).exists():
            raise LedgerMisuse("The linked entry must exist and belong to the same participant.")
        existing = self._replay(ctx, _find_by_key(ctx.key), linked=linked_entry_id, direction=direction.value)
        if existing is not None:
            return _entry(existing, replayed=True)
        settings = _read_settings()
        state = self._state(participant)
        if direction == Direction.DEBIT:
            self._need_funds(state, ctx.amount)
            effects = _Effects(balance=-ctx.amount)
        else:
            effects = _Effects(balance=ctx.amount)
        entry, _ = self._write(
            ctx, state, settings, effects, direction=direction.value, linked=linked_entry_id
        )
        return entry
