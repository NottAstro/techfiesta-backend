"""The one writer of `Attempt.state` after creation (IC-3). The database trigger `sidequest_attempt_guard` is the
guard on the edges: 4.8a allows only STARTED -> RESULT_PENDING, and 4.8b and 4.8c replace the function to add
theirs. `transition` fires `attempt_state_changed` (in a savepoint, advisory only)."""

from __future__ import annotations

from datetime import datetime

from django.db import connection

from . import hooks
from .models import Attempt


def transition(attempt: Attempt, new_state: str, *, completed_at: datetime | None = None) -> Attempt:
    """Move a locked attempt to `new_state` and fire the hook. `completed_at` is set once, with the edge that
    leaves STARTED (the database refuses a second value)."""
    if not connection.in_atomic_block:
        raise RuntimeError("An attempt changes state inside a transaction.")
    old = attempt.state
    attempt.state = new_state
    fields = ["state"]
    if completed_at is not None:
        attempt.completed_at = completed_at
        fields.append("completed_at")
    attempt.save(update_fields=fields)
    hooks.fire(hooks.ATTEMPT_STATE_CHANGED, attempt.pk, old, new_state)
    return attempt
