"""Deadlock and serialization retry (TD-22; 4.4a plan section 6, LG-16; TB-66).

`retry_on_conflict(fn)` runs one business transaction and runs it again when PostgreSQL ended it for a
deadlock (SQLSTATE 40P01) or a serialization failure (40001). Nothing else is retried: a lock timeout (55P03)
or a statement timeout (57014) would only triple the wait.

IDEMPOTENT-ONLY. `fn` must be the whole transaction (it opens and commits its own `atomic()` block) and must
have no side effect outside the database: no Redis write, no network call, no email other than through the
outbox in the same transaction. After a retry the work is simply done again, so `fn` must give the same result
the second time. It is therefore safe for the ledger engine, whose postings are idempotent by key (FR-LDG-5),
and unsafe for anything that is not.

Nested inside an open transaction (a caller's `atomic()` block, or the main test suite's wrapper) `fn` runs
exactly once: a transaction that has been aborted cannot be retried from inside.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable

from django.db import OperationalError, connection

logger = logging.getLogger(__name__)

RETRYABLE_SQLSTATES = frozenset({"40P01", "40001"})
BACKOFF_SECONDS = (0.05, 0.1, 0.2)


def sqlstate_of(exc: BaseException) -> str | None:
    """The SQLSTATE of a database error, or of the one it wraps (Django keeps psycopg's as `__cause__`)."""
    seen = 0
    current: BaseException | None = exc
    while current is not None and seen < 5:
        state = getattr(current, "sqlstate", None)
        if isinstance(state, str):
            return state
        current = current.__cause__ or current.__context__
        seen += 1
    return None


def retry_on_conflict[T](
    fn: Callable[[], T], attempts: int = 3, *, sleep: Callable[[float], None] = time.sleep
) -> T:
    """Run `fn`; on 40P01 or 40001 wait a jittered 50, 100 or 200 ms and run it again, up to `attempts` runs
    in all. The last failure is raised unchanged."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1.")
    if connection.in_atomic_block:
        return fn()
    attempt = 1
    while True:
        try:
            return fn()
        except OperationalError as exc:
            state = sqlstate_of(exc)
            if state not in RETRYABLE_SQLSTATES or attempt >= attempts:
                raise
            logger.warning("Retrying after SQLSTATE %s (attempt %d of %d failed).", state, attempt, attempts)
            sleep(BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)] * random.uniform(0.5, 1.0))  # noqa: S311
            attempt += 1
