"""Integration seam checks for ledger reversals and event cancellation markers (slice 4.6f RF-9, H-1, H-2)."""

from __future__ import annotations

from apps.events.models import RegisterableEvent
from apps.ledger import corrections


class SeamUnavailable(Exception):
    """A function another slice owns is not merged into this branch yet."""


def available() -> bool:
    return all(hasattr(corrections, name) for name in ("reverse_linked", "Authority", "ReversalPending"))


def event_cancelled(event: RegisterableEvent) -> bool:
    """Whether `event` (read under its row lock) carries the ED-10 cancellation marker."""
    return event.cancelled_at is not None
