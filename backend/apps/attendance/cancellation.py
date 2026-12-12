"""A cancelled event takes no check-in (plan 4.6e CI-17, review H1; ED-10).

DEPENDENCY ON SLICE 4.6d1 (CP-1). The event-cancellation marker `cancelled_at` is that slice's column, built
on another branch; this branch's base has no such column and none is invented here. Everything that needs the
answer goes through the two functions below, which read the column **when the model has it** and say "not
cancelled" otherwise. Once 4.6d1 is integrated the helper starts working with no change here, and the
cancelled-event tests (T-13, R-7) run against the real column. Until then they plant the answer through
`planted_cancellations` (a test-only hook, empty in production).
"""

from __future__ import annotations

from django.db.models import QuerySet

from apps.events.models import RegisterableEvent

COLUMN = "cancelled_at"
MESSAGE = "This event has been cancelled."

# Test-only: ids of events to treat as cancelled while the column does not exist on this branch.
planted_cancellations: set[int] = set()


def column_present() -> bool:
    return any(f.name == COLUMN for f in RegisterableEvent._meta.get_fields())


def is_cancelled(event: RegisterableEvent) -> bool:
    """Whether `event` (read after the gate lock, in a new statement) carries the cancellation marker."""
    if event.pk in planted_cancellations:
        return True
    return column_present() and getattr(event, COLUMN, None) is not None


def exclude_cancelled(events: QuerySet[RegisterableEvent]) -> QuerySet[RegisterableEvent]:
    if column_present():
        events = events.filter(**{f"{COLUMN}__isnull": True})
    if planted_cancellations:
        events = events.exclude(pk__in=planted_cancellations)
    return events
