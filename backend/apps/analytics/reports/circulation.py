"""The coin circulation report and its balance check (FR-ANL-12, 13; FR-TOP-6a, FR-TOP-25; plan AN-4).

Every ledger entry type (and its direction, where it has one) is mapped to exactly ONE line by `LINE_OF`.
A line is on the ISSUED side, the REMOVED side, or ZERO (it moves no balance). Line values are sums of
`balance_effect`, so a clamped reversal counts the coins it actually recovered.

The balance check compares three independent figures; the report is balanced only if all three are equal:
    (i)   issued minus removed, from the line sums,
    (ii)  the sum of `ledger_balance.balance`,
    (iii) the sum of `balance_effect` over every entry.
A type missing from the mapping is reported as `unmapped` and kept out of (i), so the imbalance shows. The
completeness test fails when a new `EntryType` is not mapped, or a type that can move a balance is mapped
to the ZERO line (K-3): a later slice cannot absorb a new type quietly.

Held coins are part of the balance until the hold settles (a hold moves no coins, OD-05); spendable
circulation is `balance - held`. Purchased and earned are coin counts, never rupees (FR-TOP-25).
"""

from __future__ import annotations

from typing import Any

from django.db.models import Count, Q, Sum

from apps.ledger.models import Balance, Hold, LedgerEntry
from apps.ledger.types import Direction, EntryType

from . import common

ISSUED, REMOVED, ZERO = "ISSUED", "REMOVED", "ZERO"
T, D = EntryType, Direction

# (line key, label, side). A type with a direction maps each direction separately.
LINES: dict[str, tuple[str, str]] = {
    "registration": ("Registration rewards", ISSUED),
    "referral": ("Referral rewards", ISSUED),
    "quest": ("SideQuest attempt rewards", ISSUED),
    "challenge": ("Challenge rewards", ISSUED),
    "winner": ("Event winner rewards", ISSUED),
    "leaderboard": ("Leaderboard rewards", ISSUED),  # FR-SQ-64a: its own line
    "prediction_bonus": ("Prediction bonuses", ISSUED),
    "topup": ("Top-up coins purchased", ISSUED),
    "manual_credit": ("Manual credits", ISSUED),
    "adjustment_credit": ("Adjustments (credit)", ISSUED),
    "reversal_credit": ("Reversals that returned coins", ISSUED),
    "redeemed": ("Redeemed at stalls", REMOVED),
    "prediction_loss": ("Lost to predictions", REMOVED),
    "challenge_fee": ("Collected as challenge acceptance fees", REMOVED),
    "expired": ("Expired", REMOVED),
    "topup_reversed": ("Top-ups reversed", REMOVED),
    "reversal_debit": ("Reversed (coins taken back)", REMOVED),
    "manual_debit": ("Manual debits", REMOVED),
    "adjustment_debit": ("Adjustments (debit)", REMOVED),
    "holds_and_returns": ("Holds, returns, pending top-ups and settlements (no balance effect)", ZERO),
}

LINE_OF: dict[EntryType, str | dict[Direction, str]] = {
    T.REGISTRATION_REWARD: "registration",
    T.REFERRAL_REWARD: "referral",
    T.QUEST_REWARD: "quest",
    T.CHALLENGE_REWARD: "challenge",
    T.WINNER_REWARD: "winner",
    T.LEADERBOARD_REWARD: "leaderboard",
    T.PREDICTION_BONUS: "prediction_bonus",
    T.TOPUP_CREDIT: "topup",
    T.MANUAL_CREDIT: "manual_credit",
    T.ADJUSTMENT: {D.CREDIT: "adjustment_credit", D.DEBIT: "adjustment_debit"},
    T.REVERSAL: {D.CREDIT: "reversal_credit", D.DEBIT: "reversal_debit"},
    T.REDEMPTION_DEBIT: "redeemed",
    T.PREDICTION_LOSS: "prediction_loss",
    T.CHALLENGE_ACCEPT_FEE: "challenge_fee",
    T.EXPIRY: "expired",
    T.TOPUP_REVERSAL: "topup_reversed",
    T.MANUAL_DEBIT: "manual_debit",
    T.PREDICTION_HOLD: "holds_and_returns",
    T.REDEMPTION_HOLD: "holds_and_returns",
    T.PREDICTION_RETURN: "holds_and_returns",
    T.REDEMPTION_RETURN: "holds_and_returns",
    T.TOPUP_PENDING: "holds_and_returns",
    T.VENDOR_SETTLEMENT: "holds_and_returns",
}
PURCHASED_LINES = ("topup", "topup_reversed")  # purchased = TOPUP_CREDIT - TOPUP_REVERSAL (FR-TOP-25)


def line_for(entry_type: str, direction: str | None) -> str | None:
    """The one line of an entry, or None if the type (or its direction) is not mapped."""
    try:
        target = LINE_OF[EntryType(entry_type)]
    except (KeyError, ValueError):
        return None
    if isinstance(target, dict):
        return target.get(Direction(direction)) if direction in {d.value for d in Direction} else None
    return target


ISSUED_LINES = tuple(key for key, (_label, side) in LINES.items() if side == ISSUED)


def issued_filter(line: str | None = None) -> Q:
    """The ledger entries behind `issued_total` (or behind one issued line of it): the same `LINE_OF` mapping
    the report sums by, so a listing of them cannot drift from the figure (FR-ANL-3)."""
    return lines_filter(ISSUED_LINES if line is None else (line,))


def lines_filter(wanted: tuple[str, ...]) -> Q:
    """The entries of the given report lines."""
    condition = Q(pk__in=[])  # matches nothing until a type is added
    for entry_type, target in LINE_OF.items():
        if isinstance(target, dict):
            for direction, key in target.items():
                if key in wanted:
                    condition |= Q(type=entry_type.value, direction=direction.value)
        elif target in wanted:
            condition |= Q(type=entry_type.value)
    return condition


def rounding_surplus() -> dict[str, Any]:
    """FR-REG-16 (B-15): the Base Coins teams hold above their event's configured reward, from the ledger:
    for each team, its rows' REGISTRATION_REWARD less their linked reversals, less the event's reward,
    counted where positive. ED-C26 caps a team's total at the reward and splits it exactly, so the expected
    figure is 0; anything else is shown, not assumed away (a reward lowered after a team was paid also shows
    here). Outside the balance equation: these coins are already in 'issued'."""
    ((coins, teams),) = common.fetch(
        """
        SELECT COALESCE(sum(n.net - ev.base_coin_reward), 0), count(*)
        FROM (
            SELECT r.team_id, sum(e.amount - COALESCE(v.back, 0)) AS net
            FROM ledger_ledgerentry e
            JOIN registrations_registration r ON r.ref = e.source_id
            LEFT JOIN (
                SELECT linked_entry_id, sum(abs_effect) AS back FROM ledger_ledgerentry
                WHERE type = 'REVERSAL' GROUP BY linked_entry_id
            ) v ON v.linked_entry_id = e.id
            WHERE e.type = 'REGISTRATION_REWARD' AND e.source_type = 'registration'
              AND r.team_id IS NOT NULL
            GROUP BY r.team_id
        ) n
        JOIN registrations_team t ON t.id = n.team_id
        JOIN events_registerableevent ev ON ev.id = t.event_id
        WHERE n.net > ev.base_coin_reward
        """
    )
    return {"available": True, "coins": int(coins), "teams": teams}


_PLATFORM_STOCK_SQL = (
    "SELECT COALESCE(sum(stock_remaining * price_coins), 0) FROM redemption_inventoryitem "
    "WHERE archived_at IS NULL AND stock_scope = 'PLATFORM'"
)
_PER_VENDOR_STOCK_SQL = (
    "SELECT COALESCE(sum(a.stock_remaining * i.price_coins), 0) FROM redemption_allocation a "
    "JOIN redemption_inventoryitem i ON i.id = a.item_id "
    "WHERE a.active AND i.archived_at IS NULL AND i.stock_scope = 'PER_VENDOR'"
)
_SPENDABLE_SQL = "SELECT COALESCE(sum(balance - held), 0) FROM ledger_balance"


def _inventory_value() -> int:
    """`redemption.selectors.remaining_stock_value()` (RD-25) in two grouped queries instead of one per item:
    free units times price over live items, a PER_VENDOR item counting each active stall's free units. A test
    proves the two agree."""
    ((platform,),) = common.fetch(_PLATFORM_STOCK_SQL)
    ((per_vendor,),) = common.fetch(_PER_VENDOR_STOCK_SQL)
    return int(platform) + int(per_vendor)


def stock_guard_figures() -> tuple[int, int]:
    """(spendable coins, coin value of free stock) for the FR-TOP-6b top-up guard: this report's two figures,
    read in ONE statement so both come from one database snapshot (a settlement moves coins and stock
    together). A test proves they equal the report's."""
    ((spendable, stock_value),) = common.fetch(
        f"SELECT ({_SPENDABLE_SQL}), ({_PLATFORM_STOCK_SQL}) + ({_PER_VENDOR_STOCK_SQL})"  # noqa: S608
    )
    return int(spendable), int(stock_value)


def compute() -> dict[str, Any]:
    """The whole report: three grouped statements and the two inventory sums (a fixed number, AN-3)."""
    grouped = (
        LedgerEntry.objects.values("type", "direction")
        .annotate(entries=Count("id"), effect=Sum("balance_effect"), gross=Sum("amount"))
        .order_by("type", "direction")
    )
    totals: dict[str, dict[str, int]] = {key: {"entries": 0, "effect": 0, "gross": 0} for key in LINES}
    unmapped: list[dict[str, Any]] = []
    all_effect = 0
    for row in grouped:
        effect = int(row["effect"] or 0)
        all_effect += effect
        line = line_for(row["type"], row["direction"])
        if line is None:
            unmapped.append(
                {
                    "type": row["type"],
                    "direction": row["direction"],
                    "entries": row["entries"],
                    "coins": effect,
                }
            )
            continue
        bucket = totals[line]
        bucket["entries"] += row["entries"]
        bucket["effect"] += effect
        bucket["gross"] += int(row["gross"] or 0)
    lines = []
    issued_total = removed_total = 0
    for key, (label, side) in LINES.items():
        bucket = totals[key]
        coins = bucket["effect"] if side == ISSUED else -bucket["effect"] if side == REMOVED else 0
        if side == ISSUED:
            issued_total += coins
        elif side == REMOVED:
            removed_total += coins
        lines.append({"key": key, "label": label, "side": side, "entries": bucket["entries"], "coins": coins})
    balances = Balance.objects.aggregate(balance=Sum("balance"), held=Sum("held"))
    active_holds = int(Hold.objects.filter(state="ACTIVE").aggregate(n=Sum("amount"))["n"] or 0)
    in_circulation = int(balances["balance"] or 0)
    held = int(balances["held"] or 0)
    by_key = {line["key"]: line["coins"] for line in lines}
    purchased = by_key["topup"] - by_key["topup_reversed"]
    earned = issued_total - by_key["topup"]
    figure_i = issued_total - removed_total
    checks = {
        "issued_minus_removed": figure_i,
        "balances_sum": in_circulation,
        "entries_effect_sum": all_effect,
    }
    # A fourth, independent check (review L5): the active holds add up to what the balances say is held.
    holds_match = active_holds == int(balances["held"] or 0)
    balanced = len(set(checks.values())) == 1 and not unmapped and holds_match
    spendable = in_circulation - held
    inventory = _inventory_value()
    excess = spendable - inventory
    return {
        "lines": lines,
        "issued_total": issued_total,
        "removed_total": removed_total,
        "in_circulation": in_circulation,
        "held": held,
        "spendable": spendable,
        "purchased": purchased,
        "earned": earned,
        "balanced": balanced,
        "checks": checks,
        "holds_check": {
            "active_holds": active_holds,
            "balances_held": int(balances["held"] or 0),
            "matches": holds_match,
        },
        "differences": {
            "balances_vs_lines": in_circulation - figure_i,
            "entries_vs_lines": all_effect - figure_i,
            "entries_vs_balances": all_effect - in_circulation,
        },
        "unmapped": unmapped,
        "inventory_value": inventory,
        "circulation_exceeds_inventory": excess > 0,
        "excess_over_inventory": max(excess, 0),
        "rounding_surplus": rounding_surplus(),
    }
