"""The database clock (as `ledger.clock`): every deadline is judged by `statement_timestamp()`, never by the
application's clock. `now()` is the one test hook (deadline tests replace it)."""

from __future__ import annotations

from datetime import datetime

from django.db import connection


def now() -> datetime:
    with connection.cursor() as cursor:
        cursor.execute("SELECT statement_timestamp()")
        return cursor.fetchone()[0]
