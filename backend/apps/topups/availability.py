"""Whether coins are on sale now (FR-TOP-3, TU-12, B-3).

`CLOSED_BY_ADMIN` is the Admin's manual switch (FR-TOP-6c). `STOCK_GUARD` is the stock-aware guard
(FR-TOP-6b), off unless an Admin sets a margin (ED-C23 is open: no value is supplied). The guard stores
nothing: it is judged from the figures at the moment of asking, so it reopens when they allow.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .constants import ClosedBy


@dataclass(frozen=True)
class Availability:
    open: bool
    closed_reason: ClosedBy | None


@dataclass(frozen=True)
class StockGuard:
    """An enabled guard: the Admin's margin and the figures it is judged against, all in coins."""

    margin_coins: int
    spendable_coins: int
    stock_value_coins: int


def guard_closes(*, margin: int | None, spendable: int, stock_value: int) -> bool:
    """The guard's formula, the literal reading of FR-TOP-6b: the value of free stock has fallen below the
    spendable coins by the margin or more. An unset margin never closes. Another basis (ED-C23 record, Q1 and
    Q4: a percentage, or counting the coins being bought) replaces this function only."""
    return margin is not None and spendable - stock_value >= margin


def check(
    *,
    rate: int | None,
    coin_expiry_at: datetime | None,
    closed_by_admin: bool,
    stock_guard: StockGuard | None,
    instant: datetime,
) -> Availability:
    """Closed while the rate is unset (AT-TOP-01), at and after the coin expiry (B-3: those coins can never be
    spent, FR-TOP-19c), while an Admin has closed sales (FR-TOP-6c) and while the stock guard is tripped
    (FR-TOP-6b). `stock_guard` is None when the guard is off, and at payment time (a top-up already started is
    honoured)."""
    if rate is None:
        return Availability(False, ClosedBy.RATE_UNSET)
    if coin_expiry_at is not None and instant >= coin_expiry_at:
        return Availability(False, ClosedBy.SPENDING_CLOSED)
    if closed_by_admin:
        return Availability(False, ClosedBy.CLOSED_BY_ADMIN)
    if stock_guard is not None and guard_closes(
        margin=stock_guard.margin_coins,
        spendable=stock_guard.spendable_coins,
        stock_value=stock_guard.stock_value_coins,
    ):
        return Availability(False, ClosedBy.STOCK_GUARD)
    return Availability(True, None)
