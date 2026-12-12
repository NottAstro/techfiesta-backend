"""The ledger session across the seam (TU-18; the `ledger.locks` pattern).

`acquire()` always calls `ledger.lock()` (G1 then G3), exactly once, and keeps the `Session` here against the
`TargetLock` it issues. `on_success` fetches it: no second `ledger.lock()` is ever taken in the block (4.4a
H-1). The lock is found by identity and is live only while the block that took it is open; a missing or dead
one is a misuse (500, rollback).
"""

from __future__ import annotations

from django.db import connection

from apps.ledger import locks as ledger_locks
from apps.ledger.engine import Session
from apps.payments.payables import TargetLock

from .errors import TopupMisuse

_KEPT = "_topups_ledger_sessions"


def keep(lock: TargetLock, session: Session) -> None:
    """Remember `session` for `lock`; forget the pairs whose block has ended."""
    live = [(held, kept) for held, kept in getattr(connection, _KEPT, []) if ledger_locks.is_live(held.path)]
    setattr(connection, _KEPT, [*live, (lock, session)])


def session_for(lock: TargetLock) -> Session:
    for held, session in getattr(connection, _KEPT, []):
        if held is lock:
            if not ledger_locks.is_live(lock.path):
                break
            return session
    raise TopupMisuse("The top-up's ledger session is missing or its atomic block has ended.")
