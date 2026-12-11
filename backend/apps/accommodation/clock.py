"""The accommodation instant: the database clock (`statement_timestamp()`), never the application's.

It decides whether a hold has lapsed and the new hold's end. Tests replace `instant` to move time; nothing else
reads the clock."""

from __future__ import annotations

from datetime import datetime

from django.db import connection


def instant() -> datetime:
    with connection.cursor() as cursor:
        cursor.execute("SELECT statement_timestamp()")
        return cursor.fetchone()[0]
