"""Orders the Admin's manual top-up close against sales in flight (4.11b2; FR-TOP-6c).

The top-up paths read the settings row without a lock (4.1 S-4), so on its own a sale that read "open"
could commit after the close. A sale takes this transaction-scoped advisory lock shared before it reads the
settings; a change of `topup_closed` takes it exclusive. Once the change has committed, every later sale reads
it. Sales do not block each other, and other settings changes do not take the lock. PostgreSQL queues lock
requests, so a stream of sales cannot starve the Admin.

A holder of the shared lock never locks the settings row, so no cycle with the settings update exists.
"""

from __future__ import annotations

import hashlib

from django.db import connection

TOPUP_SALES_LOCK_KEY = int.from_bytes(
    hashlib.sha256(b"techfiesta.festival.topup_sales").digest()[:8], "big", signed=True
)


def hold_for_sale() -> None:
    """Call inside the sale's transaction, before the settings are read."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock_shared(%s)", [TOPUP_SALES_LOCK_KEY])


def hold_for_change() -> None:
    """Call inside the settings transaction that changes `topup_closed`."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [TOPUP_SALES_LOCK_KEY])
