"""Reads for the predictions routes (slice 4.10; FR-PRD-21, 22; FR-LDG-19a). No writes, no locks.

The views call these inside `read_snapshot()`, so a body is one committed state (TD-36). A participant sees
only their own stakes (FR-PRD-22): nothing here returns another participant's stake, and per-outcome totals
are computed only for a market that sets `show_totals`.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from django.db.models import Count, Sum
from django.utils import timezone

from apps.events.models import EventState, RegisterableEvent
from apps.ledger.models import LedgerEntry

from . import eligibility, payout
from .models import Market, MarketState, Outcome, Stake, StakeState

VISIBLE_EVENT_STATES = (
    EventState.PUBLISHED.value,
    EventState.REGISTRATION_OPEN.value,
    EventState.REGISTRATION_CLOSED.value,
    EventState.LIVE.value,
)
UNRESOLVED_STATES = (MarketState.OPEN.value, MarketState.CLOSED.value)


@dataclass(frozen=True)
class OutcomeStats:
    stakes: int = 0
    participants: int = 0
    total: int = 0


def visible_market_ids(participant_id: int) -> list[int]:
    """FR-PRD-21: the OPEN markets, inside their window, of a live and unarchived event, that the participant
    is eligible for (FR-PRD-14), soonest closing first. Eligibility is judged before paging, so the count is
    true."""
    now = timezone.now()
    candidates = list(
        Market.objects.filter(
            state=MarketState.OPEN.value,
            opens_at__lte=now,
            closes_at__gt=now,
            event__state__in=VISIBLE_EVENT_STATES,
            event__archived_at__isnull=True,
        )
        .order_by("closes_at", "id")
        .values_list("pk", "event_id", "exclude_registered")
    )
    return [
        pk
        for pk, event_id, restricted in candidates
        if not (restricted and eligibility.is_registered(event_id, participant_id))
    ]


def markets_by_id(ids: list[int]) -> list[Market]:
    rows = {m.pk: m for m in Market.objects.filter(pk__in=ids).select_related("event")}
    return [rows[i] for i in ids if i in rows]


def outcomes_for(market_ids: list[int]) -> dict[int, list[Outcome]]:
    grouped: dict[int, list[Outcome]] = defaultdict(list)
    for outcome in Outcome.objects.filter(market_id__in=market_ids).order_by("market_id", "position"):
        grouped[outcome.market_id].append(outcome)
    return grouped


def my_totals(participant_id: int, market_ids: list[int]) -> dict[int, tuple[int, list[int]]]:
    """market id -> (total staked, positions staked on) for the participant's own stakes (FR-PRD-11, 21)."""
    totals: dict[int, int] = defaultdict(int)
    positions: dict[int, set[int]] = defaultdict(set)
    rows = Stake.objects.filter(participant_id=participant_id, market_id__in=market_ids).values_list(
        "market_id", "amount", "outcome__position"
    )
    for market_id, amount, position in rows:
        totals[market_id] += amount
        positions[market_id].add(position)
    return {m: (totals[m], sorted(positions[m])) for m in totals}


def outcome_totals(market_ids: list[int]) -> dict[int, int]:
    """outcome id -> coins staked on it. Only called for a market that shows totals (FR-PRD-22)."""
    return {
        row["outcome_id"]: row["total"]
        for row in Stake.objects.filter(market_id__in=market_ids)
        .values("outcome_id")
        .annotate(total=Sum("amount"))
    }


def my_stakes(participant_id: int, which: str):
    rows = Stake.objects.filter(participant_id=participant_id).select_related(
        "market", "market__event", "outcome"
    )
    if which == "active":
        rows = rows.filter(state=StakeState.ACTIVE.value)
    elif which == "settled":
        rows = rows.exclude(state=StakeState.ACTIVE.value)
    return rows.order_by("-placed_at", "-id")


def entry_refs(stakes: list[Stake]) -> dict[int, str]:
    wanted = {
        pk
        for s in stakes
        for pk in (s.hold_entry_id, s.resolution_entry_id, s.bonus_entry_id)
        if pk is not None
    }
    return dict(LedgerEntry.objects.filter(pk__in=wanted).values_list("pk", "ref"))


# --- Admin ------------------------------------------------------------------------------------------------


def admin_markets(*, state: str | None, event_id: int | None, unresolved: bool | None):
    rows = Market.objects.select_related("event").order_by("-id")
    if state is not None:
        rows = rows.filter(state=state)
    if event_id is not None:
        rows = rows.filter(event_id=event_id)
    if unresolved is True:
        rows = rows.filter(state__in=UNRESOLVED_STATES)
    elif unresolved is False:
        rows = rows.exclude(state__in=UNRESOLVED_STATES)
    return rows


def stake_stats(market_ids: list[int]) -> dict[int, OutcomeStats]:
    """outcome id -> counts, over every stake on the markets (the Admin's aggregate view)."""
    return {
        row["outcome_id"]: OutcomeStats(row["n"], row["people"], row["total"])
        for row in Stake.objects.filter(market_id__in=market_ids)
        .values("outcome_id")
        .annotate(n=Count("id"), people=Count("participant_id", distinct=True), total=Sum("amount"))
    }


def if_wins(outcome: Outcome) -> dict:
    """The settle preview (FR-PRD-15, SD-120 C2): winners and the bonus total if this outcome won, from each
    participant's own total on it."""
    per_person = (
        Stake.objects.filter(outcome_id=outcome.pk, state=StakeState.ACTIVE.value)
        .values("participant_id")
        .annotate(total=Sum("amount"))
    )
    winners = 0
    bonus_total = 0
    for row in per_person:
        winners += 1
        bonus_total += payout.bonus_for(int(row["total"]), outcome.bonus_rate_x100)
    return {"winners": winners, "bonus_total": bonus_total}


def progress(market_id: int) -> dict:
    rows = Stake.objects.filter(market_id=market_id).values("state").annotate(n=Count("id"))
    counts = {row["state"]: row["n"] for row in rows}
    return {"stakes": sum(counts.values()), "active": counts.get(StakeState.ACTIVE.value, 0)}


def unresolved_markets(event_id: int | None = None) -> list[dict]:
    """AT-PRD-17, FR-LDG-19a: every market not yet settled or voided, with the holds it still keeps and how
    long it has waited. 4.14a and 4.14b read this for the active-holds and close-out reports."""
    now = timezone.now()
    rows = Market.objects.filter(state__in=UNRESOLVED_STATES)
    if event_id is not None:
        rows = rows.filter(event_id=event_id)
    out = []
    for market in rows.order_by("id"):
        active = Stake.objects.filter(market_id=market.pk, state=StakeState.ACTIVE.value).aggregate(
            n=Count("id"), coins=Sum("amount")
        )
        since = market.closed_at or market.closes_at
        out.append(
            {
                "market": market.ref,
                "event_id": market.event_id,
                "state": market.state,
                "active_holds": active["n"],
                "held_coins": active["coins"] or 0,
                "age_seconds": max(int((now - since).total_seconds()), 0),
            }
        )
    return out


def event_of(market: Market) -> RegisterableEvent:
    return market.event
