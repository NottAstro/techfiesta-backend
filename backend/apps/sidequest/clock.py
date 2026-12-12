"""The SideQuest instant: the database clock (`statement_timestamp()`), never the application's (AT-SQ-36, the
23:50 / 00:10 IST boundary). Tests replace `instant` to move time; nothing else reads the clock."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.db import connection

IST = ZoneInfo("Asia/Kolkata")


def instant() -> datetime:
    with connection.cursor() as cursor:
        cursor.execute("SELECT statement_timestamp()")
        return cursor.fetchone()[0]


def ist_date(moment: datetime) -> date:
    return moment.astimezone(IST).date()


def festival_day_of(moment: datetime) -> int | None:
    """The festival day number the IST date of `moment` falls on (FR-SQ-12), or None when it is not a
    configured festival day. The date is derived (start + day_number - 1), as `FestivalDay` documents."""
    from apps.festival.models import FestivalDay
    from apps.festival.service import current_settings

    start = current_settings().festival_start_date
    if start is None:
        return None
    number = (ist_date(moment) - start).days + 1
    if number < 1 or not FestivalDay.objects.filter(day_number=number).exists():
        return None
    return number
