"""What every report shares: the snapshot, the figure shape, drill links, windows and small-cell suppression.

* `snapshot()` (AN-2, FR-ANL-4): one REPEATABLE READ, READ ONLY transaction under a 10 s statement timeout.
  `computed_at` is the database's `statement_timestamp()` read right after the snapshot is fixed, so every
  figure of one response is from one instant. Nothing is cached: "refresh" asks again.
* A figure is `{key, label, value, unit, available, drill}` (AN-6). `drill` is `{route, params}` naming an
  existing Admin portal page, or None where no list page exists (or where a drill would undo a suppression,
  AN-8a). `available` is false where the source module is not built: the value is then 0 or None and the
  portal says "no data yet"; no number is ever invented.
* `suppress_split()` (AN-8, AN-8a): a count from 1 to 4 is shown as "<5", and so is its complement.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.core.errors import ApiError, ErrorCode

STATEMENT_TIMEOUT_SECONDS = 10
IST = ZoneInfo("Asia/Kolkata")  # AN-10: every window is an Asia/Kolkata calendar date (FR-DATA-20)
MAX_WINDOW_DAYS = 31
DEFAULT_WINDOW_DAYS = 7
MIN_CELL = 5  # AN-8 / B-2: k = 5
SUPPRESSED = "<5"
CLEARED_LABEL = "Cleared (personal data purged)"  # AN-8a: a NULL gender code, never dropped or merged
UNIT_COUNT, UNIT_COINS, UNIT_PAISE, UNIT_PERCENT, UNIT_RATIO = "count", "coins", "paise", "percent", "ratio"


@dataclass(frozen=True)
class Snapshot:
    computed_at: datetime

    def iso(self) -> str:
        return self.computed_at.isoformat()


def _read_clock(cursor) -> datetime:
    """The snapshot's instant. A test that needs a fixed clock replaces this one function."""
    cursor.execute("SELECT statement_timestamp()")
    return cursor.fetchone()[0]


@contextmanager
def snapshot() -> Iterator[Snapshot]:
    with read_snapshot(), local_timeouts(statement=STATEMENT_TIMEOUT_SECONDS):
        with connection.cursor() as cursor:
            yield Snapshot(_read_clock(cursor))


def fetch(sql: str, params: list | tuple = ()) -> list[tuple]:
    """One parameterised statement. Callers pass values as parameters, never by formatting them in."""
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def figure(
    key: str,
    label: str,
    value: Any,
    *,
    unit: str = UNIT_COUNT,
    drill: Mapping[str, Any] | None = None,
    available: bool = True,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "value": value,
        "unit": unit,
        "available": available,
        "drill": None if drill is None else dict(drill),
    }


def drill(route: str, **params: str) -> dict[str, Any]:
    """AN-6: a portal route that exists, and the filters that narrow it to the figure's records."""
    return {"route": route, "params": {k: str(v) for k, v in params.items()}}


def percent(part: int, whole: int) -> float | None:
    """A percentage to one decimal place; a zero denominator gives None, never a division error (FR-ANL-6)."""
    return None if whole == 0 else round(100.0 * part / whole, 1)


# --- Small cells (AN-8, AN-8a) ----------------------------------------------------------------------------


def suppress_split(cells: Mapping[str | None, int], *, total_shown: bool = True) -> tuple[dict, bool]:
    """Suppress a split of one population into cells.

    Any cell from 1 to 4 becomes "<5". If exactly one cell is suppressed, the smallest other non-zero cell is
    suppressed too, so the hidden one cannot be recovered by subtraction from a visible total. If no such
    cell exists (the one non-zero cell is the whole population), the total is hidden instead. Returns the
    cells as shown (a NULL key stays NULL: the caller labels it) and whether the total may be shown. A zero is
    never suppressed: it identifies no one.
    """
    shown: dict[str | None, int | str] = {}
    hidden = [key for key, count in cells.items() if 0 < count < MIN_CELL]
    for key, count in cells.items():
        shown[key] = SUPPRESSED if key in hidden else count
    total_ok = True
    if len(hidden) == 1 and total_shown:
        others = sorted(
            ((count, str(key)) for key, count in cells.items() if key not in hidden and count > 0)
        )
        if others:
            victim = next(key for key, count in cells.items() if key not in hidden and count == others[0][0])
            shown[victim] = SUPPRESSED
        else:
            total_ok = False
    elif hidden and total_shown and sum(cells.values()) < MIN_CELL:
        total_ok = False  # every non-zero cell is hidden and the total would name their sum
    return shown, total_ok


# --- Windows (AN-10) --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Window:
    first: date
    last: date  # inclusive

    @property
    def start(self) -> datetime:
        return datetime.combine(self.first, datetime.min.time(), tzinfo=IST)

    @property
    def end(self) -> datetime:
        """Exclusive: the start of the day after `last`."""
        return datetime.combine(self.last + timedelta(days=1), datetime.min.time(), tzinfo=IST)

    def as_json(self) -> dict[str, str]:
        return {"from": self.first.isoformat(), "to": self.last.isoformat()}


def _bad(field: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED, "The request is invalid.", status=400, errors={field: message}
    )


def _date(params, name: str) -> date | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _bad(name, "Use a date as YYYY-MM-DD.") from None
    if len(value) != 10:
        raise _bad(name, "Use a date as YYYY-MM-DD.")
    return parsed


def window_from(params, *, today: date | None = None) -> Window:
    """`from` and `to` (inclusive Asia/Kolkata dates), at most 31 days; the default is the last 7 days."""
    today = today or datetime.now(IST).date()
    first, last = _date(params, "from"), _date(params, "to")
    if last is None:
        last = today if first is None else min(today, first + timedelta(days=DEFAULT_WINDOW_DAYS - 1))
    if first is None:
        first = last - timedelta(days=DEFAULT_WINDOW_DAYS - 1)
    if first > last:
        raise _bad("from", "The start date is after the end date.")
    if (last - first).days + 1 > MAX_WINDOW_DAYS:
        raise _bad("to", f"A period is at most {MAX_WINDOW_DAYS} days.")
    return Window(first, last)


def positive_int(params, name: str, *, default: int | None = None, maximum: int = 1_000_000) -> int | None:
    value = params.get(name)
    if value is None or value == "":
        return default
    if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= maximum:
        raise _bad(name, f"Use a whole number from 1 to {maximum}.")
    return int(value)
