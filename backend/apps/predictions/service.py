"""Markets, outcomes and stakes: the only creator of those rows (slice 4.10 plan sections 4, 5.1; SD-120).

Admin actions (keyword-only, never `**`, TD-49 (a); every write runs in `engine.run()`, TD-22):
create, edit, open, close, and the two declarations (settle, void). A declaration only RECORDS the resolution
on a CLOSED market (immutable once set); `settlement.py` applies it one participant at a time (FR-PRD-15).

Lock order (4.3 plan 10.1; 4.4a 5.3), every step ascending and none waiting on a lower level than one held:

    G1  the Admin `FOR SHARE` (`current_actor`, AUD-30)         | a participant `FOR KEY SHARE` + G3
    (`lock()`)
    G8  the event `FOR SHARE` (settle only: FR-PRD-6 against 4.6f's finalisation)
    G8g the event's gate `FOR SHARE` (open only: the blocker creator, `lock_gate_for_creation`)
    G12 the market `FOR NO KEY UPDATE`, or `FOR UPDATE` when `basis_version` or `multiple_outcomes` (key
    columns
        of the stake foreign keys) change; a STAKE takes the market `FOR SHARE`, which conflicts with both,
        so a
        market's state or terms cannot change under a stake while stakes by different participants run side by
        side; then the outcomes, the stakes, the audit insert.

M-2 (review): the stake body carries `basis_version`; a mismatch is a 409. FR-PRD-4: no rate changes after the
first stake. M-3: the idempotency digest covers the market reference.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.events import blockers
from apps.events import locks as event_locks
from apps.events.models import EventState, RegisterableEvent
from apps.ledger import engine, keys
from apps.ledger.engine import Actor, constraint_of
from apps.ledger.errors import LedgerRefusal, Refusal
from apps.ledger.models import LedgerEntry
from apps.ledger.sources import Source
from apps.ledger.types import HoldKind

from . import eligibility, hooks, settlement
from . import validation as v
from .models import Market, MarketState, Outcome, Resolution, Stake, StakeState

_ADMIN = frozenset({Role.ADMIN})
MARKET_PREFIX, STAKE_PREFIX = "PM-", "PS-"
# An event in these states can have a market opened and staked on (FR-PRD-5: it closes before
# RESULTS_PENDING).
OPENABLE_EVENT_STATES = frozenset(
    {
        EventState.PUBLISHED.value,
        EventState.REGISTRATION_OPEN.value,
        EventState.REGISTRATION_CLOSED.value,
        EventState.LIVE.value,
    }
)
CREATE_FIELDS = frozenset(
    {
        "event_id",
        "question",
        "description",
        "min_stake",
        "max_stake",
        "opens_at",
        "closes_at",
        "multiple_outcomes",
        "exclude_registered",
        "show_totals",
        "outcomes",
    }
)
EDIT_FIELDS = (CREATE_FIELDS - {"event_id"}) | {"revision", "reason"}
OPEN_EDITABLE = frozenset({"closes_at", "outcomes"})
FROZEN_MESSAGE = "This cannot be changed once the market is open."
STALE_MESSAGE = "The market changed while you were editing it. Reload it and try again."


@dataclass(frozen=True)
class Done:
    """What an Admin service did: the market, the HTTP status (200, 201 or 202) and whether it replayed."""

    market: Market
    status: int = 200
    replayed: bool = False


@dataclass(frozen=True)
class Staked:
    stake: Stake
    market: Market
    replayed: bool = False


# --- Hooks (race tests replace them) ----------------------------------------------------------------------


def after_market_locked() -> None:
    """Called once a stake or an Admin action holds the market lock. A no-op; the race tests pause here."""


# --- Shared reads and locks -------------------------------------------------------------------------------


def _market_or_404(ref: str) -> Market:
    market = Market.objects.filter(ref=ref).first()
    if market is None:
        raise v.not_found("There is no such market.")
    return market


def _lock_market(market_id: int, mode: str = event_locks.NO_KEY_UPDATE) -> Market:
    """G12: the market row under `mode`, read in a new statement after the lock was granted."""
    if not event_locks.lock_rows(Market, [market_id], mode):
        raise v.not_found("There is no such market.")
    after_market_locked()
    return Market.objects.get(pk=market_id)


def _new_ref(prefix: str) -> str:
    return keys.new_ref(prefix)


def _check_revision(market: Market, revision: int) -> None:
    if market.revision != revision:
        raise v.conflict("revision", STALE_MESSAGE)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


# --- Create (FR-PRD-2) ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _NewMarket:
    event_id: int
    question: str
    description: str
    min_stake: int
    max_stake: int
    opens_at: datetime
    closes_at: datetime
    multiple_outcomes: bool
    exclude_registered: bool
    show_totals: bool
    outcomes: list[tuple[str, int]]


def _clean_market(data: dict, *, creating: bool) -> dict:
    """Every field present, parsed strictly; every problem reported together. For an edit, only the fields
    present are returned."""
    problems = v.Problems()
    out: dict = {}
    present = set(data)

    def want(name: str) -> bool:
        return name in present

    if creating or want("event_id"):
        out["event_id"] = problems.run(
            v.ev.integer, "event_id", data.get("event_id"), low=1, high=v.ev.MAX_STORABLE
        )
    if creating or want("question"):
        out["question"] = problems.run(v.ev.text, "question", data.get("question"), max_length=v.MAX_QUESTION)
    if creating or want("description"):
        out["description"] = problems.run(v.optional_text, "description", data.get("description", ""))
    for name in ("min_stake", "max_stake"):
        if creating or want(name):
            out[name] = problems.run(v.ev.integer, name, data.get(name), low=1, high=v.MAX_COINS)
    for name in ("opens_at", "closes_at"):
        if creating or want(name):
            out[name] = problems.run(v.window_instant, name, data.get(name))
    defaults = {"multiple_outcomes": False, "exclude_registered": True, "show_totals": False}
    for name, default in defaults.items():
        if want(name):
            out[name] = problems.run(v.ev.boolean, name, data.get(name))
        elif creating:
            out[name] = default
    if creating:
        out["outcomes"] = v.outcome_rows("outcomes", data.get("outcomes"), problems)
    problems.check()
    return out


def _check_limits(min_stake: int, max_stake: int, opens_at, closes_at, rates: list[int]) -> None:
    errors: dict[str, str] = {}
    if max_stake < min_stake:
        errors["max_stake"] = "Must be at least the minimum stake."
    if closes_at <= opens_at:
        errors["closes_at"] = "Must be after the opening time."
    if any(not v.ceiling_ok(max_stake, rate) for rate in rates):
        errors["max_stake"] = "The bonus on the largest stake would exceed 1,000,000,000 coins."
    if errors:
        raise v.invalid(errors)


def create_market(*, actor_id: int, data: object, correlation_id: uuid.UUID) -> Done:
    """DRAFT (FR-PRD-2, FR-PRD-3: Admin only). 2 to 20 outcomes, each with its own rate (TB-27)."""
    body = v.object_body(data, CREATE_FIELDS)
    fields = _clean_market(dict(body), creating=True)
    new = _NewMarket(
        event_id=fields["event_id"],
        question=fields["question"],
        description=fields["description"],
        min_stake=fields["min_stake"],
        max_stake=fields["max_stake"],
        opens_at=fields["opens_at"],
        closes_at=fields["closes_at"],
        multiple_outcomes=fields["multiple_outcomes"],
        exclude_registered=fields["exclude_registered"],
        show_totals=fields["show_totals"],
        outcomes=fields["outcomes"],
    )
    _check_limits(new.min_stake, new.max_stake, new.opens_at, new.closes_at, [r for _, r in new.outcomes])

    def run() -> Done:
        with transaction.atomic():
            admin = current_actor(actor_id, roles=_ADMIN, lock="share")  # G1
            event = RegisterableEvent.objects.filter(pk=new.event_id).first()
            if event is None:
                raise v.invalid({"event_id": "There is no such event."})
            if event.archived_at is not None:
                raise v.invalid({"event_id": "The event is archived."})
            if event.cancelled_at is not None:  # 4.6d1 RL-22: no market is created for a cancelled event
                raise v.conflict("event", "This event has been cancelled.")
            market = _insert_market(new, admin)
            audit.record(
                AuditAction.PREDICTIONS_MARKET_CREATED,
                actor=admin,
                correlation_id=correlation_id,
                target=("prediction_market", market.ref),
                event_ref=event.ref,
                new_status=MarketState.DRAFT.value,
                metadata={
                    "market": market.ref,
                    "event": event.ref,
                    "outcomes": [
                        {"outcome": i, "bonus_rate": v.rate_text(rate)}
                        for i, (_, rate) in enumerate(new.outcomes, 1)
                    ],
                    "min_stake": new.min_stake,
                    "max_stake": new.max_stake,
                    "opens_at": new.opens_at.isoformat(),
                    "closes_at": new.closes_at.isoformat(),
                    "multiple_outcomes": new.multiple_outcomes,
                    "exclude_registered": new.exclude_registered,
                    "show_totals": new.show_totals,
                    "basis_version": 1,
                },
            )
            return Done(market, 201)

    return engine.run(run)


def _insert_market(new: _NewMarket, admin: Account) -> Market:
    for attempt in range(keys.MAX_ATTEMPTS):
        try:
            with transaction.atomic():  # the savepoint: a reference collision leaves the transaction usable
                market = Market.objects.create(
                    ref=_new_ref(MARKET_PREFIX),
                    event_id=new.event_id,
                    question=new.question,
                    description=new.description,
                    min_stake=new.min_stake,
                    max_stake=new.max_stake,
                    opens_at=new.opens_at,
                    closes_at=new.closes_at,
                    multiple_outcomes=new.multiple_outcomes,
                    exclude_registered=new.exclude_registered,
                    show_totals=new.show_totals,
                    state=MarketState.DRAFT.value,
                    basis_version=1,
                    revision=1,
                    created_by=admin,
                    resolution_reason="",
                )
            break
        except IntegrityError as exc:
            if constraint_of(exc) == "predictions_market_ref_key" and attempt + 1 < keys.MAX_ATTEMPTS:
                continue
            raise
    for position, (label, rate) in enumerate(new.outcomes, 1):
        Outcome.objects.create(market=market, position=position, label=label, bonus_rate_x100=rate)
    return market


# --- Edit (FR-PRD-3, 4) -----------------------------------------------------------------------------------


def _outcomes_of(market_id: int) -> list[Outcome]:
    return list(Outcome.objects.filter(market_id=market_id).order_by("position"))


def update_market(*, actor_id: int, ref: str, data: object, correlation_id: uuid.UUID) -> Done:
    """DRAFT: any field. OPEN: only `closes_at` (to a future instant) and, until the first stake, the rates
    (each change bumps `basis_version`; FR-PRD-4 and AT-PRD-12). A reason is required outside DRAFT."""
    ref = v.market_ref(ref)
    body = v.object_body(data, EDIT_FIELDS)
    problems = v.Problems()
    revision = problems.run(v.ev.integer, "revision", body.get("revision"), low=1, high=v.MAX_REVISION)
    changes_in = {k: val for k, val in body.items() if k not in ("revision", "reason")}
    if not changes_in:
        problems.add("body", "Send at least one field to change.")
    problems.check()
    fields = _clean_market(changes_in, creating=False)
    pre = _market_or_404(ref)
    needs_key_lock = "multiple_outcomes" in changes_in or "outcomes" in changes_in

    def run() -> Done:
        with transaction.atomic():
            admin = current_actor(actor_id, roles=_ADMIN, lock="share")
            market = _lock_market(pre.pk, event_locks.UPDATE if needs_key_lock else event_locks.NO_KEY_UPDATE)
            _check_revision(market, revision)
            if market.state not in (MarketState.DRAFT.value, MarketState.OPEN.value):
                raise v.conflict("state", f"A {market.state} market can no longer be edited.")
            outside_draft = market.state != MarketState.DRAFT.value
            text = v.reason(body.get("reason"), required=outside_draft, message="A reason is required.")
            if outside_draft:
                frozen = sorted(set(changes_in) - OPEN_EDITABLE)
                if frozen:
                    raise v.invalid({name: FROZEN_MESSAGE for name in frozen}, FROZEN_MESSAGE, status=409)
            before, after = _apply_edit(market, fields, changes_in.get("outcomes"))
            market.revision += 1
            market.save()
            audit.record(
                AuditAction.PREDICTIONS_MARKET_UPDATED,
                actor=admin,
                correlation_id=correlation_id,
                target=("prediction_market", market.ref),
                reason=text,
                previous_status=market.state,
                new_status=market.state,
                metadata={
                    "market": market.ref,
                    "before": before,
                    "after": after,
                    "revision": market.revision,
                    "basis_version": market.basis_version,
                },
            )
            return Done(market, 200)

    return engine.run(run)


_EDITABLE_SCALARS = (
    "question",
    "description",
    "min_stake",
    "max_stake",
    "opens_at",
    "closes_at",
    "multiple_outcomes",
    "exclude_registered",
    "show_totals",
)


def _apply_edit(market: Market, fields: dict, outcomes_raw) -> tuple[dict, dict]:
    """Apply the validated changes under the market lock; return the audit's before and after."""
    before: dict = {}
    after: dict = {}
    draft = market.state == MarketState.DRAFT.value
    for name in _EDITABLE_SCALARS:
        if name in fields and fields[name] != getattr(market, name):
            before[name] = _plain(getattr(market, name))
            after[name] = _plain(fields[name])
            setattr(market, name, fields[name])
    if "closes_at" in after and not draft and market.closes_at <= timezone.now():
        raise v.invalid({"closes_at": "Must be a future instant while the market is open."})
    existing = _outcomes_of(market.pk)
    rates_now = [o.bonus_rate_x100 for o in existing]
    if outcomes_raw is not None:
        sub = v.Problems()
        if draft:
            rows = v.outcome_rows("outcomes", outcomes_raw, sub)
            sub.check()
            before["outcomes"] = [
                {"outcome": o.position, "label": o.label, "bonus_rate": v.rate_text(o.bonus_rate_x100)}
                for o in existing
            ]
            after["outcomes"] = [
                {"outcome": i, "label": label, "bonus_rate": v.rate_text(rate)}
                for i, (label, rate) in enumerate(rows, 1)
            ]
            Outcome.objects.filter(market_id=market.pk).delete()
            for position, (label, rate) in enumerate(rows, 1):
                Outcome.objects.create(market=market, position=position, label=label, bonus_rate_x100=rate)
            rates_now = [rate for _, rate in rows]
        else:
            wanted = v.rate_rows("outcomes", outcomes_raw, sub)
            sub.check()
            by_position = {o.position: o for o in existing}
            if set(wanted) != set(by_position):
                raise v.invalid({"outcomes": "List every outcome, with its new rate."})
            changed = {p: r for p, r in wanted.items() if by_position[p].bonus_rate_x100 != r}
            if changed:
                if Stake.objects.filter(market_id=market.pk).exists():
                    raise v.conflict(
                        "outcomes", "A stake has been placed, so the bonus basis can no longer change."
                    )
                before["outcomes"] = [
                    {"outcome": p, "bonus_rate": v.rate_text(by_position[p].bonus_rate_x100)}
                    for p in sorted(changed)
                ]
                after["outcomes"] = [
                    {"outcome": p, "bonus_rate": v.rate_text(changed[p])} for p in sorted(changed)
                ]
                for position, rate in changed.items():
                    Outcome.objects.filter(pk=by_position[position].pk).update(bonus_rate_x100=rate)
                market.basis_version += 1  # FR-PRD-16: stakes after this carry the new version
                rates_now = [wanted[p] for p in sorted(wanted)]
    if not before and not after:
        raise v.invalid({"body": v.ev.NO_CHANGE_MESSAGE})
    _check_limits(market.min_stake, market.max_stake, market.opens_at, market.closes_at, rates_now)
    return before, after


def _plain(value):
    return value.isoformat() if isinstance(value, datetime) else value


# --- Open and close (FR-PRD-5) ----------------------------------------------------------------------------


def open_market(*, actor_id: int, ref: str, revision: object, correlation_id: uuid.UUID) -> Done:
    """DRAFT to OPEN. The event's gate is taken `FOR SHARE` first (it is a blocker creator; 4.3 contract 2),
    then the event is re-read: a market opens only while the event is PUBLISHED to LIVE and unarchived."""
    ref = v.market_ref(ref)
    rev = v.whole("revision", revision, low=1, high=v.MAX_REVISION)
    pre = _market_or_404(ref)

    def run() -> Done:
        with transaction.atomic():
            admin = current_actor(actor_id, roles=_ADMIN, lock="share")  # G1
            state = blockers.lock_gate_for_creation(pre.event_id)  # G8g, then the state in a new statement
            market = _lock_market(pre.pk)  # G12
            _check_revision(market, rev)
            if market.state != MarketState.DRAFT.value:
                raise v.conflict("state", f"The market is {market.state}, not DRAFT.")
            archived = RegisterableEvent.objects.filter(pk=pre.event_id, archived_at__isnull=False).exists()
            if RegisterableEvent.objects.filter(pk=pre.event_id, cancelled_at__isnull=False).exists():
                # 4.6d1 RL-22: the cancelling Admin holds the gate `FOR NO KEY UPDATE`, so this read (after
                # our `FOR SHARE` on it) sees the marker; no market opens on a cancelled event.
                raise v.conflict("event", "This event has been cancelled.")
            if state not in OPENABLE_EVENT_STATES or archived:
                raise v.conflict("event", "The event is not in a state a market can open for.")
            now = timezone.now()
            if market.closes_at <= now:
                raise v.conflict("closes_at", "The closing time has passed. Edit the market first.")
            market.state = MarketState.OPEN.value
            market.opened_at = now
            market.revision += 1
            market.save(update_fields=["state", "opened_at", "revision"])
            audit.record(
                AuditAction.PREDICTIONS_MARKET_OPENED,
                actor=admin,
                correlation_id=correlation_id,
                target=("prediction_market", market.ref),
                previous_status=MarketState.DRAFT.value,
                new_status=MarketState.OPEN.value,
                metadata={"market": market.ref, "closes_at": market.closes_at.isoformat()},
            )
            return Done(market, 200)

    return engine.run(run)


def close_market(
    *, actor_id: int, ref: str, revision: object, reason: object, correlation_id: uuid.UUID
) -> Done:
    """Admin closes an OPEN market early (a reason is required). The job and the event's move close the
    others (`hooks.close_market`)."""
    ref = v.market_ref(ref)
    rev = v.whole("revision", revision, low=1, high=v.MAX_REVISION)
    text = v.reason(reason, required=True, message="A reason is required to close a market early.")
    pre = _market_or_404(ref)

    def run() -> Done:
        with transaction.atomic():
            admin = current_actor(actor_id, roles=_ADMIN, lock="share")
            market = _lock_market(pre.pk)
            _check_revision(market, rev)
            if market.state != MarketState.OPEN.value:
                raise v.conflict("state", f"The market is {market.state}, not OPEN.")
            hooks.close_market(
                market, by=admin, now=timezone.now(), correlation_id=correlation_id, reason=text
            )
            return Done(market, 200)

    return engine.run(run)


# --- Declare a resolution (FR-PRD-6, 7, 15, 18) -----------------------------------------------------------


def declare(
    *,
    actor_id: int,
    ref: str,
    revision: object,
    winning_outcome: object,
    reason: object,
    void: bool,
    correlation_id: uuid.UUID,
) -> Done:
    """Record the resolution of a CLOSED market: the winning outcome (settle; only once the event is
    ADMIN_FINALIZED, FR-PRD-6, SD-120 C3) or a void (FR-PRD-7: any time, with a reason). The same declaration
    again replays (200, FR-PRD-18); a different one is a 409. The coins move in `settlement.apply`, one
    participant per transaction, resumed by the beat job."""
    ref = v.market_ref(ref)
    problems = v.Problems()
    rev = problems.run(v.ev.integer, "revision", revision, low=1, high=v.MAX_REVISION)
    position = None
    if not void:
        position = problems.run(v.ev.integer, "winning_outcome", winning_outcome, low=1, high=v.MAX_OUTCOMES)
    text = problems.run(v.reason, reason, required=void, message="A reason is required to void a market.")
    problems.check()
    pre = _market_or_404(ref)

    def run() -> Done:
        with transaction.atomic():
            admin = current_actor(actor_id, roles=_ADMIN, lock="share")  # G1
            event = None
            if not void:  # G8: serialises with 4.6f's finalisation edges
                event_locks.lock_rows(RegisterableEvent, [pre.event_id], event_locks.SHARE)
                event = RegisterableEvent.objects.filter(pk=pre.event_id).first()
            market = _lock_market(pre.pk)  # G12
            if market.resolution is not None:
                return _replayed(market, void=void, position=position)
            _check_revision(market, rev)
            if market.state != MarketState.CLOSED.value:
                raise v.conflict("state", "Close the market first.")
            winner = None
            if not void:
                if event is None or event.state != EventState.ADMIN_FINALIZED.value:
                    raise v.conflict("event", "The event's results are not final yet (FR-PRD-6).")
                winner = Outcome.objects.filter(market_id=market.pk, position=position).first()
                if winner is None:
                    raise v.invalid({"winning_outcome": "There is no such outcome."})
            return declare_locked(
                market,
                admin=admin,
                event_ref=event.ref if event is not None else "",
                void=void,
                winner=winner,
                position=position,
                text=text,
                correlation_id=correlation_id,
            )

    return engine.run(run)


def declare_locked(
    market: Market,
    *,
    admin: Account,
    event_ref: str,
    void: bool,
    winner: Outcome | None,
    position: int | None,
    text: str,
    correlation_id: uuid.UUID,
) -> Done:
    """Record the resolution of a CLOSED market the caller holds `FOR NO KEY UPDATE` inside its own
    transaction (G12). `declare` calls it after its checks; the event cancellation's void (4.6d1 RL-3,
    `hooks.void_for_cancelled_event`) calls it for every market, so a declaration has one body."""
    now = timezone.now()
    market.resolution = Resolution.VOID.value if void else Resolution.OUTCOME.value
    market.winning_outcome_id = None if winner is None else winner.pk
    market.resolution_reason = text
    market.resolved_by = admin
    market.resolved_at = now
    market.resolution_correlation_id = correlation_id
    market.revision += 1
    stakes = Stake.objects.filter(market_id=market.pk, state=StakeState.ACTIVE.value).count()
    if stakes == 0:  # nothing to apply: the market completes in this transaction
        settlement.complete(market, now=now, correlation_id=correlation_id)
    else:
        market.save(
            update_fields=[
                "resolution",
                "winning_outcome_id",
                "resolution_reason",
                "resolved_by",
                "resolved_at",
                "resolution_correlation_id",
                "revision",
            ]
        )
    audit.record(
        AuditAction.PREDICTIONS_MARKET_VOIDED if void else AuditAction.PREDICTIONS_MARKET_SETTLED,
        actor=admin,
        correlation_id=correlation_id,
        target=("prediction_market", market.ref),
        event_ref=event_ref,
        reason=text,
        previous_status=MarketState.CLOSED.value,
        new_status=market.state,
        metadata={
            "market": market.ref,
            "winning_outcome": position if not void else None,
            "stakes": stakes,
            "basis_version": market.basis_version,
        },
    )
    if stakes:
        transaction.on_commit(settlement.enqueue)
    return Done(market, 202 if stakes else 200)


def _replayed(market: Market, *, void: bool, position: int | None) -> Done:
    """FR-PRD-18: the same declaration again changes nothing. A different one is a 409."""
    if void and market.resolution == Resolution.VOID.value:
        return Done(market, 200, replayed=True)
    if not void and market.resolution == Resolution.OUTCOME.value:
        winner = (
            Outcome.objects.filter(pk=market.winning_outcome_id).values_list("position", flat=True).first()
        )
        if winner == position:
            return Done(market, 200, replayed=True)
    raise v.conflict("state", f"This market was already {market.resolution.lower()}d differently.")


# --- Stakes (FR-PRD-8 to 14) ------------------------------------------------------------------------------


def _digest(body: dict) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _engine_error(refusal: LedgerRefusal) -> ApiError:
    """The engine's refusals a stake can meet (plan 4.3 step 9). Anything else is a programming error."""
    if refusal.reason == Refusal.ACCOUNT_NOT_ACTIVE:
        return ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, "Your account is not active.", status=403)
    if refusal.reason == Refusal.COIN_SPENDING_CLOSED:
        return v.coded(ErrorCode.COIN_SPENDING_CLOSED, "Coin spending has closed.")
    if refusal.reason == Refusal.INSUFFICIENT_COINS:
        return v.coded(ErrorCode.INSUFFICIENT_COINS, "Not enough available coins.", field="amount")
    raise engine.LedgerMisuse(f"Unexpected refusal {refusal.code} from a stake.") from refusal


def place_stake(
    *,
    participant_id: int,
    market_ref: str,
    outcome: object,
    amount: object,
    basis_version: object,
    request_key: object,
    correlation_id: uuid.UUID,
) -> Staked:
    """One stake is one PREDICTION hold (FR-PRD-9). `Idempotency-Key` is required (stakes add up, FR-PRD-11,
    so a double tap must not stake twice); the same key and body replays, another body is a 409."""
    ref = v.market_ref(market_ref)
    problems = v.Problems()
    position = problems.run(v.ev.integer, "outcome", outcome, low=1, high=v.MAX_OUTCOMES)
    coins = problems.run(v.ev.integer, "amount", amount, low=1, high=v.MAX_COINS)
    version = problems.run(v.ev.integer, "basis_version", basis_version, low=1, high=v.MAX_REVISION)
    try:
        key = v.request_key(request_key)
    except ApiError as refused:
        problems.add("idempotency_key", refused.errors["idempotency_key"])
        key = ""
    problems.check()
    pre = Market.objects.filter(ref=ref).first()  # a plain read, before any lock (review L-2)
    if pre is None or pre.state == MarketState.DRAFT.value:
        raise v.not_found("There is no such market.")
    digest = _digest(
        {"op": "stake", "market": ref, "outcome": position, "amount": coins, "basis_version": version}
    )

    def run() -> Staked:
        with transaction.atomic():
            session = engine.lock(participants=[participant_id], actor=Actor.participant(participant_id))
            existing = Stake.objects.filter(participant_id=participant_id, request_key=key).first()
            if existing is not None:
                return _replayed_stake(existing, digest)
            market = _lock_market(pre.pk, event_locks.SHARE)  # G12: conflicts with close, edit and declare
            _judge_market(market, session.instant)
            if market.exclude_registered and eligibility.is_registered(market.event_id, participant_id):
                raise v.coded(
                    ErrorCode.ELIGIBILITY_FAILED,
                    "You are registered for this event, so you cannot stake on it.",
                    field="market",
                )
            if version != market.basis_version:
                raise v.conflict("basis_version", "The market's terms changed. Reload it and try again.")
            chosen = Outcome.objects.filter(market_id=market.pk, position=position).first()
            if chosen is None:
                raise v.invalid({"outcome": "There is no such outcome."})
            if coins < market.min_stake:
                raise v.invalid({"amount": f"The smallest stake is {market.min_stake} coins."})
            mine = Stake.objects.filter(market_id=market.pk, participant_id=participant_id)
            if not market.multiple_outcomes and mine.exclude(outcome_id=chosen.pk).exists():
                raise v.conflict("outcome", "You may stake on one outcome of this market only.")
            staked = mine.aggregate(total=Sum("amount"))["total"] or 0
            if staked + coins > market.max_stake:
                raise v.coded(
                    ErrorCode.STAKE_LIMIT_EXCEEDED,
                    f"At most {max(market.max_stake - staked, 0)} more coins may be staked on this market.",
                    field="amount",
                )
            try:
                stake, hold = _write_stake(
                    session, market, chosen, participant_id, coins, key, digest, correlation_id
                )
            except _Replay as replay:
                return _replayed_stake(replay.stake, digest)
            entry_ref = (
                LedgerEntry.objects.filter(pk=hold.hold_entry_id).values_list("ref", flat=True).first()
            )
            audit.record(
                AuditAction.PREDICTIONS_STAKE_PLACED,
                actor=session.accounts[participant_id],
                correlation_id=correlation_id,
                participant=session.accounts[participant_id],
                target=("prediction_stake", stake.ref),
                metadata={
                    "market": market.ref,
                    "stake": stake.ref,
                    "outcome": chosen.position,
                    "amount": coins,
                    "bonus_rate": v.rate_text(chosen.bonus_rate_x100),
                    "basis_version": market.basis_version,
                    "transaction_id": entry_ref,
                    "hold": hold.ref,
                },
            )
            return Staked(stake, market)

    try:
        return engine.run(run)
    except LedgerRefusal as refusal:
        raise _engine_error(refusal) from refusal


class _Replay(Exception):
    def __init__(self, stake: Stake) -> None:
        super().__init__("replay")
        self.stake = stake


def _replayed_stake(existing: Stake, digest: str) -> Staked:
    if existing.request_hash != digest:
        raise v.conflict("idempotency_key", "This Idempotency-Key was already used for a different request.")
    return Staked(existing, Market.objects.get(pk=existing.market_id), replayed=True)


def _judge_market(market: Market, instant: datetime) -> None:
    """The market must be OPEN, inside its window at the posting instant (LG-10), and its event live and
    unarchived (FR-PRD-8, FR-PRD-5): else 409 MARKET_CLOSED, nothing written."""
    event = RegisterableEvent.objects.filter(pk=market.event_id).values("state", "archived_at").first()
    open_now = (
        market.state == MarketState.OPEN.value
        and market.opens_at <= instant < market.closes_at
        and event is not None
        and event["archived_at"] is None
        and event["state"] in OPENABLE_EVENT_STATES
    )
    if not open_now:
        raise v.coded(ErrorCode.MARKET_CLOSED, "This market is not open for stakes.", field="market")


def _write_stake(session, market, chosen, participant_id, coins, key, digest, correlation_id):
    for attempt in range(keys.MAX_ATTEMPTS):
        ref = _new_ref(STAKE_PREFIX)
        try:
            with transaction.atomic():  # the savepoint: the hold and the stake stand or fall together
                hold = session.hold(
                    participant=participant_id,
                    kind=HoldKind.PREDICTION,
                    amount=coins,
                    source=Source("prediction_stake", ref),
                    correlation_id=correlation_id,
                )
                stake = Stake.objects.create(
                    ref=ref,
                    market=market,
                    participant_id=participant_id,
                    outcome=chosen,
                    amount=coins,
                    bonus_rate_x100=chosen.bonus_rate_x100,
                    basis_version=market.basis_version,
                    multiple_outcomes=market.multiple_outcomes,
                    state=StakeState.ACTIVE.value,
                    hold_entry_id=hold.hold_entry_id,
                    request_key=key,
                    request_hash=digest,
                    correlation_id=correlation_id,
                    placed_at=session.instant,
                )
            return stake, hold
        except IntegrityError as exc:
            name = constraint_of(exc)
            if name in ("predictions_stake_ref_key", "predictions_stake_hold_key") and (
                attempt + 1 < keys.MAX_ATTEMPTS
            ):
                continue  # a reference collided: draw a new one (LG-8)
            if name == "predictions_stake_request_key":
                original = Stake.objects.filter(participant_id=participant_id, request_key=key).first()
                if original is not None:
                    raise _Replay(original) from exc  # converges on the original
            if name == "predictions_stake_one_outcome":
                raise v.conflict("outcome", "You may stake on one outcome of this market only.") from exc
            raise
    raise engine.LedgerMisuse("A stake reference could not be drawn.")  # pragma: no cover
