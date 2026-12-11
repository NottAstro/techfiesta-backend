"""The payout (SD-120 C1, C2; OD-07 (b); FR-PRD-15, 17). One pure function, no database.

A winning stake comes back in full (a `PREDICTION_RETURN`), plus ONE bonus per participant and market: the
participant's total ACTIVE stake on the winning outcome times the outcome's rate, rounded UP to a whole coin.
Rounding the total, not each stake, means splitting a stake earns nothing extra (review H-1)."""

from __future__ import annotations


def bonus_for(total_staked: int, rate_x100: int) -> int:
    """⌈total_staked × rate⌉ for a rate in hundredths (150 is 1.50), by exact integer arithmetic."""
    if isinstance(total_staked, bool) or not isinstance(total_staked, int) or total_staked < 1:
        raise ValueError("The staked total must be a positive whole number.")
    if isinstance(rate_x100, bool) or not isinstance(rate_x100, int) or not 1 <= rate_x100 <= 10_000:
        raise ValueError("The rate must be from 1 to 10,000 hundredths.")
    return (total_staked * rate_x100 + 99) // 100
