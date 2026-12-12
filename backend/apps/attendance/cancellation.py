"""A cancelled event takes no check-in (plan 4.6e CI-17, review H1; ED-10).

DEPENDENCY ON SLICE 4.6d1 (CP-1). The event-cancellation marker `cancelled_at` is that slice's column, built
on another branch; this branch's base has no such column and none is invented here. Everything that needs the
answer goes through the two functions below, which read the column **when the model has it** and say "not
cancelled" otherwise. Once 4.6d1 is integrated the helper starts working with no change here, and the
cancelled-event tests (T-13, R-7) run against the real column. Until then they plant the answer by
monkeypatching these functions (nothing test-only lives in this module).
"""

from __future__ import annotations

from django.db.models import QuerySet

from apps.events.models import RegisterableEvent

COLUMN = "cancelled_at"
MESSAGE = "This event has been cancelled."


def column_present() -> bool:
    return any(f.name == COLUMN for f in RegisterableEvent._meta.get_fields())


def is_cancelled(event: RegisterableEvent) -> bool:
    """Whether `event` (read after the gate lock, in a new statement) carries the cancellation marker.

    CP-Z GATE (slice record section 4): when 4.6d1 integrates, replace the body with
    `return event.cancelled_at is not None` and delete `column_present`, so a drifted column name
    raises and the check-in is refused instead of failing open.
    `tests/attendance/test_cancellation_drift.py` fails meanwhile if the database has the column and the
    model does not."""
    return column_present() and getattr(event, COLUMN, None) is not None


def exclude_cancelled(events: QuerySet[RegisterableEvent]) -> QuerySet[RegisterableEvent]:
    if column_present():
        events = events.filter(**{f"{COLUMN}__isnull": True})
    return events
