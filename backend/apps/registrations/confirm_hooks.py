"""Who is told that a registration was confirmed (slice 4.9c, plan section 5.2). A consumer registers from its
own `AppConfig.ready()`; `registrations` imports no consumer. `confirmation.py` is the only caller.

A hook runs inside the confirming transaction, which already holds the registration rows. Each runs in its own
savepoint: it must only insert, must be idempotent, takes no row lock of its own and may not raise. An
exception is logged and swallowed, so a hook can never undo a confirmation or a payment."""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from datetime import datetime

from django.db import transaction

logger = logging.getLogger(__name__)

PAYMENT = "PAYMENT"
ZERO_TOTAL = "ZERO_TOTAL"
TEAM = "TEAM"
REINSTATEMENT = "REINSTATEMENT"
CAUSES = (PAYMENT, ZERO_TOTAL, TEAM, REINSTATEMENT)

# Each is `fn(registration_ids, *, instant, cause)`.
_HOOKS: list[Callable] = []


def register(hook: Callable) -> Callable:
    if hook not in _HOOKS:
        _HOOKS.append(hook)
    return hook


def unregister(hook: Callable) -> None:
    if hook in _HOOKS:
        _HOOKS.remove(hook)


def fire(registration_ids: Collection[int], *, instant: datetime, cause: str) -> None:
    ids = tuple(registration_ids)
    if not ids:
        return
    for hook in list(_HOOKS):
        try:
            with transaction.atomic():
                hook(ids, instant=instant, cause=cause)
        except Exception:  # noqa: BLE001  (a consumer fault must never undo the confirmation)
            logger.error("Registration confirm hook %s failed", hook.__name__, exc_info=True)
