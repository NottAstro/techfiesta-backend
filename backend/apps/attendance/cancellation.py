"""A cancelled event takes no check-in (plan 4.6e CI-17, review H1; ED-10).

The event-cancellation marker is `events.cancelled_at` (slice 4.6d1). It is read DIRECTLY: a drifted column
name
raises, and the check-in is refused instead of failing open (the 4.6e security review's H1). Everything that
needs
the answer goes through the two functions below.
"""

from __future__ import annotations

from django.db.models import QuerySet

from apps.events.models import RegisterableEvent

MESSAGE = "This event has been cancelled."


def is_cancelled(event: RegisterableEvent) -> bool:
    """Whether `event` (read after the gate lock, in a new statement) carries the cancellation marker."""
    return event.cancelled_at is not None


def exclude_cancelled(events: QuerySet[RegisterableEvent]) -> QuerySet[RegisterableEvent]:
    return events.filter(cancelled_at__isnull=True)
