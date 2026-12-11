"""The checkout instant (the 4.4a LG-10 pattern): the database clock, read once after the locks are granted.
It decides the registration window, the live-reservation count and the order's `created_at` and expiry, so
every row's time is the moment its rules were judged. Tests move settings, never the clock; `checkout_instant`
is the one test hook."""

from __future__ import annotations

from datetime import datetime

from django.db import connection


def checkout_instant() -> datetime:
    with connection.cursor() as cursor:
        cursor.execute("SELECT statement_timestamp()")
        return cursor.fetchone()[0]
