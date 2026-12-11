"""Applying a declared resolution, one participant per transaction (SD-120 C2; FR-PRD-15, 18; plan 5.2).

A declaration (`service.declare`) only records the resolution on a CLOSED market. This module moves the coins.
Per participant, in ascending id, in ONE transaction (`engine.run`, TD-22; review M-6):

    G1 + G3  `engine.lock(participants=[p], actor=SYSTEM)`  (the only ledger lock of the block)
    G12      the market `FOR NO KEY UPDATE`, then the participant's ACTIVE stakes `FOR NO KEY UPDATE`
    ascending,
             then (inside the engine) each hold row

    losing stake      `settle`  -> PREDICTION_LOSS, stake LOST
    winning stake     `release` -> PREDICTION_RETURN, stake WON
    voided market     `release` -> PREDICTION_RETURN, stake RETURNED
    winning outcome   ONE `PREDICTION_BONUS` for the participant on the market: the total ACTIVE stake on the
                      winning outcome times its rate, rounded up (`payout.bonus_for`), linked to the
                      participant's
                      first (lowest id) winning hold and recorded on that stake (SD-120 C2)

Idempotent at every layer (FR-PRD-18): the declaration is immutable (CHECK and trigger), each posting is keyed
by its hold (`ledger_entry_one_resolution`, `ledger_entry_one_bonus`), and each stake changes once, under
its row
lock and the guard trigger, so a second run finds nothing ACTIVE and changes no balance. The market becomes
SETTLED or VOIDED, with `completed_at`, only when no stake is ACTIVE (the trigger refuses earlier). An error
rolls back that participant only; it is logged and the run goes on, and the next beat run retries it.

`Session.bonus()` is a minting path (review M-4): this module is its only caller, with the SYSTEM actor
(`tests/predictions/test_bonus_guard.py` fails any other call site).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from django.db import transaction
from django.db.models import Count, Sum

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import locks as event_locks
from apps.ledger import engine
from apps.ledger.engine import Actor
from apps.ledger.errors import LedgerMisuse
from apps.ledger.models import Hold

from . import payout
from .models import Market, MarketState, Resolution, Stake, StakeState

logger = logging.getLogger(__name__)

_SAVED = ["state", "resolution_entry", "resolved_at", "bonus_amount", "bonus_entry"]


def after_participant_locked() -> None:
    """Called once a participant's ledger locks and the market lock are held. A no-op; races pause here."""


def enqueue() -> None:
    """After the declaration commits: ask the worker to apply it. Never raises (the commit has happened,
    and the
    beat job resumes an unapplied declaration within a minute)."""
    from . import tasks

    try:
        tasks.apply_resolutions.delay()
    except Exception:  # noqa: BLE001  (the broker is down: the beat job resumes it)
        logger.exception("Could not enqueue the prediction settlement; the beat job will resume it.")


def complete(market: Market, *, now: datetime, correlation_id: uuid.UUID | None = None) -> Market:
    """SETTLED or VOIDED, with `completed_at`, under the caller's market lock and with no ACTIVE stake left
    (the trigger refuses otherwise). One `predictions.resolution_applied` row (SYSTEM)."""
    voided = market.resolution == Resolution.VOID.value
    previous = market.state
    market.state = MarketState.VOIDED.value if voided else MarketState.SETTLED.value
    market.completed_at = now
    market.save(
        update_fields=[
            "state",
            "completed_at",
            "resolution",
            "winning_outcome_id",
            "resolution_reason",
            "resolved_by",
            "resolved_at",
            "resolution_correlation_id",
            "revision",
        ]
    )
    counts = {
        row["state"]: (row["n"], row["coins"], row["bonus"] or 0)
        for row in Stake.objects.filter(market_id=market.pk)
        .values("state")
        .annotate(n=Count("id"), coins=Sum("amount"), bonus=Sum("bonus_amount"))
    }
    audit.record(
        AuditAction.PREDICTIONS_RESOLUTION_APPLIED,
        actor=audit.SYSTEM,
        correlation_id=correlation_id or market.resolution_correlation_id or uuid.uuid4(),
        target=("prediction_market", market.ref),
        previous_status=previous,
        new_status=market.state,
        metadata={
            "market": market.ref,
            "resolution": market.resolution,
            "won": counts.get(StakeState.WON.value, (0, 0, 0))[0],
            "lost": counts.get(StakeState.LOST.value, (0, 0, 0))[0],
            "returned": counts.get(StakeState.RETURNED.value, (0, 0, 0))[0],
            "bonus_total": sum(c[2] for c in counts.values()),
            "loss_total": counts.get(StakeState.LOST.value, (0, 0, 0))[1] or 0,
        },
    )
    return market


def _lock_stakes(market_id: int, participant_id: int) -> list[Stake]:
    ids = list(
        Stake.objects.filter(
            market_id=market_id, participant_id=participant_id, state=StakeState.ACTIVE.value
        )
        .order_by("id")
        .values_list("pk", flat=True)
    )
    locked: list[Stake] = []
    for stake_id in ids:  # one statement per row, ascending (the events/locks.py pattern)
        event_locks.lock_rows(Stake, [stake_id], event_locks.NO_KEY_UPDATE)
        stake = Stake.objects.get(pk=stake_id)
        if stake.state == StakeState.ACTIVE.value:  # re-checked under the lock: a rival run may have won
            locked.append(stake)
    return locked


def apply_participant(market_id: int, participant_id: int) -> bool:
    """Resolve one participant's ACTIVE stakes on the market in one transaction. True when anything
    changed."""

    def run() -> bool:
        with transaction.atomic():
            session = engine.lock(participants=[participant_id], actor=Actor.system())  # G1, G3
            if not event_locks.lock_rows(Market, [market_id], event_locks.NO_KEY_UPDATE):  # G12
                return False
            market = Market.objects.get(pk=market_id)
            if market.resolution is None or market.state != MarketState.CLOSED.value:
                return False  # not declared, or already completed by another run
            after_participant_locked()
            stakes = _lock_stakes(market_id, participant_id)
            if not stakes:
                return False
            correlation_id = market.resolution_correlation_id
            holds = {
                h.hold_entry_id: h
                for h in Hold.objects.filter(hold_entry_id__in=[s.hold_entry_id for s in stakes])
            }
            void = market.resolution == Resolution.VOID.value
            winners: list[Stake] = []
            for stake in stakes:
                hold = holds[stake.hold_entry_id]
                if void or stake.outcome_id == market.winning_outcome_id:
                    entry = session.release(hold_id=hold.pk, correlation_id=correlation_id)
                    stake.state = StakeState.RETURNED.value if void else StakeState.WON.value
                    if not void:
                        winners.append(stake)
                else:
                    entry = session.settle(hold_id=hold.pk, correlation_id=correlation_id)
                    stake.state = StakeState.LOST.value
                stake.resolution_entry_id = entry.id
                stake.resolved_at = session.instant
            if winners:
                rates = {s.bonus_rate_x100 for s in winners}
                if len(rates) != 1:
                    raise LedgerMisuse("One outcome's stakes carry different rates.")
                anchor = winners[0]  # the lowest id: the stakes are ordered
                total = sum(s.amount for s in winners)
                amount = payout.bonus_for(total, anchor.bonus_rate_x100)
                bonus = session.bonus(
                    hold_id=holds[anchor.hold_entry_id].pk, amount=amount, correlation_id=correlation_id
                )
                anchor.bonus_amount = amount
                anchor.bonus_entry_id = bonus.id
            for stake in stakes:
                stake.save(update_fields=_SAVED)
            if not Stake.objects.filter(market_id=market_id, state=StakeState.ACTIVE.value).exists():
                complete(market, now=session.instant)
            return True

    return engine.run(run)


def _pending_participants(market_id: int) -> list[int]:
    return sorted(
        set(
            Stake.objects.filter(market_id=market_id, state=StakeState.ACTIVE.value).values_list(
                "participant_id", flat=True
            )
        )
    )


def apply_market(market_id: int) -> tuple[int, int]:
    """Apply a declared resolution; return (participants resolved, participants that failed). Every failure is
    logged and isolated, and the market stays CLOSED for the next run (K-4)."""
    resolved = failed = 0
    ref = Market.objects.filter(pk=market_id).values_list("ref", flat=True).first()
    for participant_id in _pending_participants(market_id):
        try:
            if apply_participant(market_id, participant_id):
                resolved += 1
        except Exception:  # noqa: BLE001  (isolated: one participant must not hold up the others)
            failed += 1
            logger.exception(
                "Applying market %s for participant %s failed; the next run retries.", ref, participant_id
            )
    return resolved, failed


def apply_pending(limit: int = 100) -> int:
    """The beat job's body: every CLOSED market with a declared resolution, ascending id. Returns the number
    of participants resolved."""
    resolved = 0
    for market_id in (
        Market.objects.filter(state=MarketState.CLOSED.value, resolution__isnull=False)
        .order_by("id")
        .values_list("pk", flat=True)[:limit]
    ):
        try:
            done, _ = apply_market(market_id)
            resolved += done
        except Exception:  # noqa: BLE001
            logger.exception("Applying market id %s failed; the next run retries.", market_id)
    return resolved
