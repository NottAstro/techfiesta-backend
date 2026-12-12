"""The hook registry (IC-3). Created empty in 4.8a; 4.8c fires `attempt_approved` and
`attempt_reward_reversed`, and `attempts.transition` (4.8c) fires `attempt_state_changed`.

Every hook runs in its own savepoint: it must only insert, must be idempotent and may not raise. An exception
is logged (refs only) and swallowed, so a hook can never roll back the business operation."""

from __future__ import annotations

import logging
from collections.abc import Callable

from django.db import transaction

logger = logging.getLogger(__name__)

ATTEMPT_APPROVED = "attempt_approved"  # (attempt_id, *, by_human: bool)
ATTEMPT_REWARD_REVERSED = "attempt_reward_reversed"  # (attempt_id, reversal_entry_ref)
ATTEMPT_STATE_CHANGED = "attempt_state_changed"  # (attempt_id, old, new)
NAMES = (ATTEMPT_APPROVED, ATTEMPT_REWARD_REVERSED, ATTEMPT_STATE_CHANGED)

_HOOKS: dict[str, list[Callable]] = {name: [] for name in NAMES}


def register(name: str, hook: Callable) -> Callable:
    if name not in _HOOKS:
        raise ValueError(f"Unknown SideQuest hook: {name}")
    if hook not in _HOOKS[name]:
        _HOOKS[name].append(hook)
    return hook


def unregister(name: str, hook: Callable) -> None:
    if hook in _HOOKS.get(name, []):
        _HOOKS[name].remove(hook)


def fire(name: str, *args, **kwargs) -> None:
    for hook in list(_HOOKS[name]):
        try:
            with transaction.atomic():
                hook(*args, **kwargs)
        except Exception:  # noqa: BLE001  (a consumer fault must never undo the operation)
            logger.error("SideQuest hook %s failed", name, exc_info=True)
