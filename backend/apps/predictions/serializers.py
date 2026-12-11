"""The shapes of the predictions routes (plan section 6; FR-PRD-21, 22).

A participant's body never carries an internal id, an idempotency key or another participant's stake (I-8,
FR-PRD-22). Rates are two-decimal STRINGS, never floats (OD-07). `total_staked` on an outcome is null
unless the
market shows totals. The Admin body adds the per-outcome aggregates and the settle preview."""

from __future__ import annotations

from datetime import datetime

from django.utils import timezone

from . import selectors
from . import validation as v
from .models import Market, Outcome, Resolution, Stake, StakeState


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


def _participant_event(market: Market) -> dict:
    return {"id": market.event.ref, "title": market.event.title}


def participant_market(
    market: Market,
    outcomes: list[Outcome],
    *,
    mine: tuple[int, list[int]] | None,
    totals: dict[int, int] | None,
) -> dict:
    staked, positions = mine or (0, [])
    return {
        "id": market.ref,
        "event": _participant_event(market),
        "question": market.question,
        "description": market.description,
        "outcomes": [
            {
                "outcome": o.position,
                "label": o.label,
                "bonus_rate": v.rate_text(o.bonus_rate_x100),
                "total_staked": (totals or {}).get(o.pk, 0) if market.show_totals else None,
            }
            for o in outcomes
        ],
        "min_stake": market.min_stake,
        "max_stake": market.max_stake,
        "opens_at": _iso(market.opens_at),
        "closes_at": _iso(market.closes_at),
        "multiple_outcomes": market.multiple_outcomes,
        "basis_version": market.basis_version,
        "mine": {
            "total_staked": staked,
            "remaining": max(market.max_stake - staked, 0),
            "outcomes": positions,
        },
    }


def stake_row(stake: Stake, refs: dict[int, str]) -> dict:
    """One of the participant's own stakes (FR-PRD-21). `result` is what settlement did, not what a later
    reversal changed (the transaction history shows those)."""
    state = stake.state
    result = {
        "returned": stake.amount if state in (StakeState.WON.value, StakeState.RETURNED.value) else 0,
        "bonus": stake.bonus_amount or 0,
        "lost": stake.amount if state == StakeState.LOST.value else 0,
    }
    return {
        "id": stake.ref,
        "market": {
            "id": stake.market.ref,
            "question": stake.market.question,
            "state": stake.market.state,
            "event": _participant_event(stake.market),
        },
        "outcome": stake.outcome.position,
        "outcome_label": stake.outcome.label,
        "amount": stake.amount,
        "bonus_rate": v.rate_text(stake.bonus_rate_x100),
        "basis_version": stake.basis_version,
        "state": state,
        "placed_at": _iso(stake.placed_at),
        "resolved_at": _iso(stake.resolved_at),
        "result": result,
        "transactions": {
            "hold": refs.get(stake.hold_entry_id),
            "resolution": refs.get(stake.resolution_entry_id),
            "bonus": refs.get(stake.bonus_entry_id),
        },
    }


def admin_market(market: Market) -> dict:
    outcomes = selectors.outcomes_for([market.pk])[market.pk]
    stats = selectors.stake_stats([market.pk])
    progress = selectors.progress(market.pk)
    resolution = None
    if market.resolution is not None:
        winner = next((o.position for o in outcomes if o.pk == market.winning_outcome_id), None)
        resolution = {
            "kind": market.resolution,
            "winning_outcome": winner if market.resolution == Resolution.OUTCOME.value else None,
            "reason": market.resolution_reason,
            "by": None if market.resolved_by_id is None else market.resolved_by.full_name,
            "at": _iso(market.resolved_at),
        }
    return {
        "id": market.ref,
        "event": {
            "id": market.event_id,
            "ref": market.event.ref,
            "title": market.event.title,
            "state": market.event.state,
        },
        "question": market.question,
        "description": market.description,
        "outcomes": [
            {
                "outcome": o.position,
                "label": o.label,
                "bonus_rate": v.rate_text(o.bonus_rate_x100),
                "stakes": stats.get(o.pk, selectors.OutcomeStats()).stakes,
                "participants": stats.get(o.pk, selectors.OutcomeStats()).participants,
                "total_staked": stats.get(o.pk, selectors.OutcomeStats()).total,
                "if_wins": selectors.if_wins(o),
            }
            for o in outcomes
        ],
        "min_stake": market.min_stake,
        "max_stake": market.max_stake,
        "opens_at": _iso(market.opens_at),
        "closes_at": _iso(market.closes_at),
        "multiple_outcomes": market.multiple_outcomes,
        "exclude_registered": market.exclude_registered,
        "show_totals": market.show_totals,
        "state": market.state,
        "basis_version": market.basis_version,
        "revision": market.revision,
        "has_stakes": progress["stakes"] > 0,
        "progress": progress,
        "resolution": resolution,
        "created_at": _iso(market.created_at),
        "opened_at": _iso(market.opened_at),
        "closed_at": _iso(market.closed_at),
        "completed_at": _iso(market.completed_at),
    }


def admin_row(market: Market, progress: dict) -> dict:
    """A list row for the Admin: enough to find a market and see how far its resolution has come."""
    return {
        "id": market.ref,
        "event": {
            "id": market.event_id,
            "ref": market.event.ref,
            "title": market.event.title,
            "state": market.event.state,
        },
        "question": market.question,
        "state": market.state,
        "opens_at": _iso(market.opens_at),
        "closes_at": _iso(market.closes_at),
        "revision": market.revision,
        "progress": progress,
        "resolution": market.resolution,
    }
