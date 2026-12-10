"""Database timeouts (TD-22; 4.4a plan section 6, LG-15).

The runtime role's connections carry three server-side limits, set per connection through the libpq `options`
parameter (`DB_RUNTIME_TIMEOUTS` in `config/settings/base.py`; `database_settings("runtime")`):

* `lock_timeout` 15 s: a wait for a row, table or advisory lock gives up with SQLSTATE 55P03.
* `statement_timeout` 30 s: above the lock timeout, so a lock wait reports 55P03 rather than 57014.
* `idle_in_transaction_session_timeout` 180 s: above the worst SMTP send made while an account row lock is
  held (SD-86; `EMAIL_TIMEOUT` x 10 operations + margin) and far above the 4.15a file step. A test asserts the
  inequality, so a later `EMAIL_TIMEOUT` change cannot break it silently.

The owner role (migrations, tests, the committed race suite) sets none. `local_timeouts()` overrides them for
one transaction, for the named long jobs only.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from django.db import connection

_SETTINGS = {
    "lock": "lock_timeout",
    "statement": "statement_timeout",
    "idle": "idle_in_transaction_session_timeout",
}


def _milliseconds(seconds: float) -> str:
    if isinstance(seconds, bool) or not isinstance(seconds, int | float) or seconds < 0:
        raise ValueError("A timeout is a non-negative number of seconds.")
    return f"{int(seconds * 1000)}ms"


@contextmanager
def local_timeouts(
    *, lock: float | None = None, statement: float | None = None, idle: float | None = None
) -> Iterator[None]:
    """Override the named timeouts (in seconds; 0 disables one) for the rest of the open transaction, then
    restore the earlier values. `SET LOCAL` semantics: nothing outlives the transaction."""
    if not connection.in_atomic_block:
        raise RuntimeError("local_timeouts() must be used inside a transaction.")
    wanted = {"lock": lock, "statement": statement, "idle": idle}
    previous: dict[str, str] = {}
    with connection.cursor() as cursor:
        for key, seconds in wanted.items():
            if seconds is None:
                continue
            name = _SETTINGS[key]
            # one statement: the select list is evaluated left to right, so the old value is read before the
            # new one is set (SET LOCAL)
            cursor.execute(
                "SELECT current_setting(%s), set_config(%s, %s, true)", [name, name, _milliseconds(seconds)]
            )
            previous[name] = cursor.fetchone()[0]
    yield
    # Restored on a NORMAL exit only. After an error inside the block the transaction may be aborted
    # (25P02) or
    # its savepoint rolled back (which undoes the SET LOCAL by itself), and a statement here would mask the
    # original error, for example a 57014 that the API must answer as 503.
    with connection.cursor() as cursor:
        for name, value in previous.items():
            cursor.execute("SELECT set_config(%s, %s, true)", [name, value])
