"""The posting instant (LG-10).

`lock()` reads it once, after its locks are granted. That instant decides the coin cut-off and a redemption
hold's `expires_at`, and is written to `created_at`, so every entry's `created_at` is the moment its rules
were
judged. It is the database clock (`statement_timestamp()`), never the application's. Tests move settings,
not the
clock; `posting_instant` is the one test hook (hold-age tests replace it).
"""

from __future__ import annotations

from datetime import datetime

from django.db import connection


def posting_instant() -> datetime:
    with connection.cursor() as cursor:
        cursor.execute("SELECT statement_timestamp()")
        return cursor.fetchone()[0]
