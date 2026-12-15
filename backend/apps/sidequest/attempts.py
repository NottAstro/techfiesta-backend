"""The one writer of `Attempt.state` after creation (IC-3). The database trigger `sidequest_attempt_guard`
is the
guard on the edges: 4.8a allows only STARTED -> RESULT_PENDING, and 4.8b and 4.8c replace the function to add
theirs. `transition` fires `attempt_state_changed` (in a savepoint, advisory only)."""

from __future__ import annotations

from datetime import datetime

from django.db import connection

from . import hooks
from .models import Attempt


def transition(
    attempt: Attempt,
    new_state: str,
    *,
    completed_at: datetime | None = None,
    extra_fields: dict[str, object] | None = None,
) -> Attempt:
    """Move a locked attempt to `new_state` and fire the hook. `completed_at` is set once, with the edge that
    leaves STARTED (the database refuses a second value)."""
    if not connection.in_atomic_block:
        raise RuntimeError("An attempt changes state inside a transaction.")
    old = attempt.state
    attempt.state = new_state
    attempt.version += 1
    fields = ["state", "version"]
    if completed_at is not None:
        attempt.completed_at = completed_at
        fields.append("completed_at")
    if extra_fields:
        for name, value in extra_fields.items():
            setattr(attempt, name, value)
            if name not in fields:
                fields.append(name)
    attempt.save(update_fields=fields)
    hooks.fire(hooks.ATTEMPT_STATE_CHANGED, attempt.pk, old, new_state)
    return attempt


def bump_version(attempt: Attempt, extra_fields: dict[str, object] | None = None) -> Attempt:
    """Bump optimistic `version` (and optional fields) on a locked attempt without moving its state."""
    if not connection.in_atomic_block:
        raise RuntimeError("An attempt changes inside a transaction.")
    changed = ["version"]
    attempt.version += 1
    if extra_fields:
        for name, value in extra_fields.items():
            setattr(attempt, name, value)
            changed.append(name)
    attempt.save(update_fields=changed)
    return attempt


def apply_result(
    attempt: Attempt,
    new_state: str | None,
    fields: dict[str, object],
    *,
    completed_at: datetime | None = None,
) -> Attempt:
    """Store a result on a locked attempt in ONE update (4.8b): the result columns and, unless the attempt is
    `FLAGGED` (the flag governs: `new_state` is then None), the new state. `completed_at` is set once, only
    when the attempt had none. Fires `attempt_state_changed` when the state moves."""
    if not connection.in_atomic_block:
        raise RuntimeError("An attempt changes inside a transaction.")
    old = attempt.state
    changed = [*fields, "version"]
    attempt.version += 1
    for name, value in fields.items():
        setattr(attempt, name, value)
    if new_state is not None and new_state != old:
        attempt.state = new_state
        changed.append("state")
    if completed_at is not None and attempt.completed_at is None:
        attempt.completed_at = completed_at
        changed.append("completed_at")
    attempt.save(update_fields=changed)
    if new_state is not None and new_state != old:
        hooks.fire(hooks.ATTEMPT_STATE_CHANGED, attempt.pk, old, new_state)
    return attempt
