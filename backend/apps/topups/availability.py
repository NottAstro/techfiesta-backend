"""Whether coins are on sale now (FR-TOP-3, TU-12, B-3).

`CLOSED_BY_ADMIN` is the Admin's manual switch (FR-TOP-6c). The stock guard (FR-TOP-6b) is not built; when
it is, it adds `STOCK_GUARD` to `ClosedBy` and to `check`, and nowhere else.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .constants import ClosedBy


@dataclass(frozen=True)
class Availability:
    open: bool
    closed_reason: ClosedBy | None


def check(
    *, rate: int | None, coin_expiry_at: datetime | None, closed_by_admin: bool, instant: datetime
) -> Availability:
    """Closed while the rate is unset (AT-TOP-01), and at or after the coin expiry (B-3: those coins can
    never be spent, FR-TOP-19c), and while an Admin has closed sales (FR-TOP-6c)."""
    if rate is None:
        return Availability(False, ClosedBy.RATE_UNSET)
    if coin_expiry_at is not None and instant >= coin_expiry_at:
        return Availability(False, ClosedBy.SPENDING_CLOSED)
    if closed_by_admin:
        return Availability(False, ClosedBy.CLOSED_BY_ADMIN)
    return Availability(True, None)
