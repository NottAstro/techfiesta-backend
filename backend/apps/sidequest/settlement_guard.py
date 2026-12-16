"""IC-4 (4.8d): refuse new attempts or imports for a day whose leaderboard settlement has committed
(409 `DAY_SETTLED`)."""

from __future__ import annotations

from . import errors
from .models import DaySettlement


def refuse_if_settled(day: int) -> None:
    if DaySettlement.objects.filter(day_id=day).exists():
        raise errors.day_settled()
