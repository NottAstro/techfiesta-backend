"""Post-commit hooks fired after a confirmed registration checks in (slice 4.8e: Mystery SESSION_ATTENDANCE).

Every hook runs from `transaction.on_commit`, after the check-in transaction, and opens its own transaction
(so it can retry a serialisation failure). Its errors are logged, never raised: a failed consumer must not
turn a committed check-in into an error. A missed Mystery completion is repaired by
`manage.py sidequest_mystery_reconcile`.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable

logger = logging.getLogger(__name__)

_ON_RECORDED: list[Callable] = []


def register_on_recorded(hook: Callable) -> Callable:
    """Register a post-commit attendance hook (idempotent)."""
    if hook not in _ON_RECORDED:
        _ON_RECORDED.append(hook)
    return hook


def unregister_on_recorded(hook: Callable) -> None:
    if hook in _ON_RECORDED:
        _ON_RECORDED.remove(hook)


def fire_attendance_recorded(
    *,
    registration_id: int,
    event_id: int,
    participant_id: int,
    staff_id: int,
    attended_at,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> None:
    for hook in list(_ON_RECORDED):
        try:
            hook(
                registration_id=registration_id,
                event_id=event_id,
                participant_id=participant_id,
                staff_id=staff_id,
                attended_at=attended_at,
                correlation_id=correlation_id,
                source_address=source_address,
            )
        except Exception:  # noqa: BLE001  (a consumer fault must never break check-in)
            logger.error("Attendance post-commit hook failed for event %s", event_id, exc_info=True)
