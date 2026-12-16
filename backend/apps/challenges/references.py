"""What in this app refers to a festival day."""

from __future__ import annotations

from collections.abc import Sequence

from .models import ChallengePool


def pool_day_references(day_numbers: Sequence[int]) -> dict[int, list[str]]:
    """`festival.days.register_day_reference_check` hook: a day that has a pool cannot be removed."""
    found: dict[int, list[str]] = {}
    rows = ChallengePool.objects.filter(festival_day__in=day_numbers).values_list("festival_day", "ref")
    for day, ref in rows:
        found.setdefault(day, []).append(f"Challenge pool {ref}")
    return found
