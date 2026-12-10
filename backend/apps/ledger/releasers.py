"""Per-source-type releasers of expired redemption holds (4.4a plan 5.7, LG-18; FR-LDG-19, FR-RDM-14).

When a REDEMPTION hold expires, the stock that backs it must go back inside the lock order (G11, before the
ledger rows), so each consumer slice registers a releaser for its source type (4.12 for `redemption`). A hold
whose source type has no registered releaser FAILS CLOSED (`LedgerMisuse`): the job counts and logs it and the
hold stays ACTIVE, rather than coins being released while stock is not. The default releaser below is a
building block that a consumer composes into its own; it is registered only in tests.

A releaser is `(hold_id, correlation_id) -> bool`: it opens its own atomic block, takes `lock_for_hold(...,
skip_locked=True)`, re-checks that the hold is ACTIVE and past its `expires_at`, releases it and returns
True; it
returns False when it skipped the hold (busy, resolved, or not yet due).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from django.db import transaction

from . import engine
from .errors import LedgerMisuse
from .types import HoldState

Releaser = Callable[[int, uuid.UUID], bool]
_REGISTRY: dict[str, Releaser] = {}


def register(source_type: str, releaser: Releaser) -> None:
    _REGISTRY[source_type] = releaser


def registered() -> list[str]:
    """The source types that have a releaser: the only holds the expiry job can act on."""
    return sorted(_REGISTRY)


def unregister(source_type: str) -> None:
    _REGISTRY.pop(source_type, None)


def get(source_type: str) -> Releaser:
    try:
        return _REGISTRY[source_type]
    except KeyError:
        raise LedgerMisuse(f"No releaser is registered for the source type {source_type!r}.") from None


def default_releaser(hold_id: int, correlation_id: uuid.UUID) -> bool:
    """Release one expired REDEMPTION hold as SYSTEM, never waiting (M-1)."""
    with transaction.atomic():
        locked = engine.lock_for_hold(hold_id=hold_id, actor=engine.Actor.system(), skip_locked=True)
        if locked is None:
            return False
        session, hold = locked
        if (
            hold.state != HoldState.ACTIVE.value
            or hold.expires_at is None
            or hold.expires_at > session.instant
        ):
            return False
        session.release(hold_id=hold.id, correlation_id=correlation_id)
        return True
