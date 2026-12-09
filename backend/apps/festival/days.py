"""Festival days (SRS FR-SYS-5, FR-SYS-6; 4.1 plan S-3, DP-1, DP-3..DP-7).

The day count derives from the two dates; a day's date is start + (day_number - 1) and is never stored.
`FestivalDay` rows hold only the day number and the label, are upserted by `day_number` (never renumbered) and
are written only by the settings service, in the settings transaction, under the settings row lock (G4).

Lock modes follow S-3 (revised, R1 C 4.1-3): only when the count or a label changes; kept rows whose label
changes `FOR NO KEY UPDATE`, rows to delete `FOR UPDATE`, ascending `day_number`; the reference check is a new
statement after those locks. A slice that stores a reference to a day (4.3 schedule slots) registers a
reference check with `register_day_reference_check`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, timedelta

from django.db import connection
from django.utils import timezone

from .models import MAX_FESTIVAL_DAYS, FestivalDay

# A reference check takes the day numbers about to be removed and returns, for each referenced day, the titles
# of what references it (used in the refusal text). It must run in its own statement(s) (S-3 step 3).
DayReferenceCheck = Callable[[Sequence[int]], dict[int, list[str]]]
_REFERENCE_CHECKS: list[DayReferenceCheck] = []


def register_day_reference_check(check: DayReferenceCheck) -> DayReferenceCheck:
    """Register a function that reports what references the given day numbers. Idempotent."""
    if check not in _REFERENCE_CHECKS:
        _REFERENCE_CHECKS.append(check)
    return check


def unregister_day_reference_check(check: DayReferenceCheck) -> None:
    if check in _REFERENCE_CHECKS:
        _REFERENCE_CHECKS.remove(check)


class DaysReferenced(Exception):
    """A day to be removed is referenced; `referenced` maps its day number to the titles that reference it."""

    def __init__(self, referenced: dict[int, list[str]]) -> None:
        super().__init__("A festival day that is referenced cannot be removed.")
        self.referenced = referenced

    def message(self) -> str:
        parts = [
            f"Day {day} has schedule slots for: {', '.join(titles) or 'scheduled events'}."
            for day, titles in sorted(self.referenced.items())
        ]
        return " ".join(parts) + " Move or remove them first."


def day_count(start: date | None, end: date | None) -> int:
    """The number of festival days: 0 until both dates are set (DP-1, DP-3)."""
    if start is None or end is None or end < start:
        return 0
    return (end - start).days + 1


def span_problem(start: date | None, end: date | None) -> str | None:
    """The reason the pair of dates is refused (DP-2, DP-3, DP-4), or None."""
    if end is None:
        return None
    if start is None:
        return "Set the start date first."
    if end < start:
        return "Must not be before the start date."
    if (end - start).days + 1 > MAX_FESTIVAL_DAYS:
        return f"The festival may last at most {MAX_FESTIVAL_DAYS} days."
    return None


def derive_days(start: date | None, end: date | None) -> list[date]:
    """The date of each festival day, day 1 first."""
    return [start + timedelta(days=i) for i in range(day_count(start, end))] if start else []


def stored_labels() -> list[str | None]:
    """The labels of the stored day rows as a list indexed by day_number - 1 (gaps are None)."""
    rows = dict(FestivalDay.objects.order_by("day_number").values_list("day_number", "label"))
    return [rows.get(day) for day in range(1, max(rows, default=0) + 1)]


def day_entries(start: date | None, end: date | None, labels: Sequence[str | None]) -> list[dict]:
    """The derived days with their dates and labels, for the API payloads."""
    return [
        {
            "day": number,
            "date": day.isoformat(),
            "label": labels[number - 1] if number <= len(labels) else None,
        }
        for number, day in enumerate(derive_days(start, end), start=1)
    ]


def reconcile_days(old_labels: Sequence[str | None], new_labels: Sequence[str | None]) -> None:
    """Bring the day rows from `old_labels` to `new_labels` (S-3 revised). Run in the settings transaction,
    after the settings row (G4) is locked: only this code inserts or deletes day rows, so the stored rows are
    exactly `old_labels`. Raises `DaysReferenced` (nothing written) when a day to remove is referenced."""
    old_count, new_count = len(old_labels), len(new_labels)
    kept = min(old_count, new_count)
    relabelled = [day for day in range(1, kept + 1) if old_labels[day - 1] != new_labels[day - 1]]
    if new_count == old_count and not relabelled:
        return  # a date shift that keeps the count, or an info-only edit: no day lock at all
    if not connection.in_atomic_block:
        raise RuntimeError("Day rows are reconciled inside the settings transaction.")
    removed = list(range(new_count + 1, old_count + 1))
    if relabelled:  # a label edit never blocks a 4.3 slot writer's FOR KEY SHARE
        list(
            FestivalDay.objects.select_for_update(no_key=True)
            .filter(day_number__in=relabelled)
            .order_by("day_number")
            .values_list("pk", flat=True)
        )
    if removed:
        list(
            FestivalDay.objects.select_for_update()
            .filter(day_number__in=removed)
            .order_by("day_number")
            .values_list("pk", flat=True)
        )
        referenced: dict[int, list[str]] = {}
        for check in _REFERENCE_CHECKS:  # a new statement after the locks (S-3 step 3)
            for day, titles in check(removed).items():
                referenced.setdefault(day, []).extend(titles)
        if referenced:
            raise DaysReferenced(referenced)
    now = timezone.now()
    for day in relabelled:
        FestivalDay.objects.filter(day_number=day).update(label=new_labels[day - 1], updated_at=now)
    if new_count > old_count:
        FestivalDay.objects.bulk_create(
            [
                FestivalDay(day_number=day, label=new_labels[day - 1])
                for day in range(old_count + 1, new_count + 1)
            ]
        )
    if removed:
        FestivalDay.objects.filter(day_number__gt=new_count).delete()
