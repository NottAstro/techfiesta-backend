"""The cells of one result row, cleaned and judged for completeness and plausibility (slice 4.8b; plan B.3
"Row fields complete and plausible", FR-SQ-36 "Result fields complete and within plausible
ranges", FR-SQ-28b).

A pure function over the raw cell values: no database and no clock. Every refusal names the FIELD and a
constant reason, never the value (SD-88). A row with a problem becomes `REJECTED_ROW` (SQB-6: the attempt is
untouched, so a hand-typing error does not burn a participant's daily attempt).

Numbers are read as decimals so 97.5 stays 97.5. Conventions (documented for the staff template):
accuracy is 0 to 100 (a trailing `%` in a text cell is dropped); time taken is in seconds (a column headed in
milliseconds is read as such), or text as `mm:ss`, `mm:ss.fff` or `hh:mm:ss`; the festival day is a day number
(1 to 999), a date as text (`YYYY-MM-DD`) or an Excel date serial (20000 and above).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow

from apps.accounts.models import UNIQUE_USER_ID_PATTERN

from . import columns as col
from .xlsx_reader import NO_VALUE, XlsxError

INCOMPLETE = "ROW_INCOMPLETE"
IMPLAUSIBLE = "ROW_IMPLAUSIBLE"
CONTROL = "ROW_CONTROL_CHARACTERS"
IDENTITY_INVALID = "ROW_IDENTITY_INVALID"

UID = re.compile(UNIQUE_USER_ID_PATTERN.replace("$", r"\Z"))
SAP = re.compile(r"^[0-9]{8,12}\Z")
HANDLE = re.compile(r"^[\x21-\x7e]{1,64}\Z")
CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,23}\Z")
TERMINAL = re.compile(r"^[A-Za-z0-9._-]{1,24}\Z")
PLAIN = re.compile(r"^[\x20-\x7e]{1,64}\Z")
ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\Z")
CLOCK = re.compile(r"^(?:(\d{1,3}):)?(\d{1,3}):(\d{1,2}(?:\.\d{1,3})?)\Z")
EXCEL_EPOCH = date(1899, 12, 30)
EXCEL_EPOCH_1904 = date(1904, 1, 1)
EXCEL_SERIAL_MIN = 20_000
EXCEL_SERIAL_MAX = 100_000  # ~year 2173; bounds timedelta(days=...) against OverflowError
MAX_DECIMAL_EXPONENT = 30
MAX_TIME_MS = 86_400_000  # below 24 h
MAX_STRING = 200


@dataclass
class ParsedRow:
    handle: str = ""
    unique_user_id: str = ""
    sap_id: str = ""
    event_ref: str = ""
    day: int | None = None
    attempt_number: int | None = None
    tier_code: str = ""
    accuracy: Decimal | None = None
    time_taken_ms: int | None = None
    terminal_code: str = ""
    score: Decimal | None = None
    speed: Decimal | None = None
    error_count: int | None = None
    external_result_id: str = ""
    problems: list[tuple[str, str]] = field(default_factory=list)  # (field, reason code)

    @property
    def ok(self) -> bool:
        return not self.problems

    def first_problem(self) -> tuple[str, str] | None:
        return self.problems[0] if self.problems else None


def _blank(value: object) -> bool:
    return value is None or value is NO_VALUE or (isinstance(value, str) and value.strip() == "")


def _text(value: object) -> str | None:
    """The cell as clean text, or None when it is not text-like (a bool, an error cell)."""
    if isinstance(value, bool) or isinstance(value, XlsxError):
        return None
    if isinstance(value, Decimal):
        if not value.is_finite() or abs(value.adjusted()) > MAX_DECIMAL_EXPONENT:
            return None
        try:
            return (
                format(value.normalize(), "f") if value == value.to_integral_value() else format(value, "f")
            )
        except (Overflow, InvalidOperation, OverflowError):
            return None
    return str(value).strip()


def _control(text: str) -> bool:
    return any(unicodedata.category(ch).startswith("C") for ch in text)


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or isinstance(value, XlsxError):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() and abs(value.adjusted()) <= MAX_DECIMAL_EXPONENT else None
    try:
        out = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return out if out.is_finite() and abs(out.adjusted()) <= MAX_DECIMAL_EXPONENT else None


def _whole(value: object) -> int | None:
    number = _decimal(value)
    if number is None:
        return None
    try:
        if number != number.to_integral_value():
            return None
        return int(number)
    except (Overflow, InvalidOperation, OverflowError):
        return None


def parse(
    raw: dict[str, object],
    *,
    milliseconds: bool = False,
    date1904: bool = False,
    festival_start: date | None = None,
) -> ParsedRow:
    out = ParsedRow()
    problems = out.problems

    def need(name: str) -> object | None:
        value = raw.get(name)
        if _blank(value):
            problems.append((name, INCOMPLETE))
            return None
        return value

    def clean(name: str, value: object, pattern: re.Pattern[str], *, upper: bool = False) -> str:
        text = _text(value)
        if text is None or not text:
            problems.append((name, IMPLAUSIBLE))
            return ""
        if _control(text) or len(text) > MAX_STRING:
            problems.append((name, CONTROL))
            return ""
        text = text.upper() if upper else text
        if not pattern.fullmatch(text):
            problems.append((name, IMPLAUSIBLE))
            return ""
        return text

    # Control characters in the name column are refused too, though the name is never stored.
    name_cell = raw.get(col.NAME)
    if isinstance(name_cell, str) and _control(name_cell):
        problems.append((col.NAME, CONTROL))

    if (value := need(col.HANDLE)) is not None:
        out.handle = clean(col.HANDLE, value, HANDLE)
    if (value := need(col.UNIQUE_USER_ID)) is not None:
        out.unique_user_id = clean(col.UNIQUE_USER_ID, value, UID, upper=True)
    if not _blank(raw.get(col.SAP_ID)):
        out.sap_id = clean(col.SAP_ID, raw[col.SAP_ID], SAP)
    if (value := need(col.EVENT)) is not None:
        out.event_ref = clean(col.EVENT, value, PLAIN)
    if (value := need(col.DAY)) is not None:
        out.day = _festival_day(value, date1904=date1904, start=festival_start)
        if out.day is None:
            problems.append((col.DAY, IMPLAUSIBLE))
    if not _blank(raw.get(col.ATTEMPT_NUMBER)):  # a blank cell is tolerated (hand-made file)
        number = _whole(raw[col.ATTEMPT_NUMBER])
        if number is None or not 1 <= number <= 1000:
            problems.append((col.ATTEMPT_NUMBER, IMPLAUSIBLE))
        else:
            out.attempt_number = number
    if (value := need(col.TIER)) is not None:
        text = _text(value)
        if text is None or _control(text):
            problems.append((col.TIER, IMPLAUSIBLE))
        else:
            out.tier_code = re.sub(r"[\s-]+", "_", text.upper())
            if not CODE.fullmatch(out.tier_code):
                problems.append((col.TIER, IMPLAUSIBLE))
                out.tier_code = ""
    if (value := need(col.ACCURACY)) is not None:
        text = _text(value)
        number = _decimal(text[:-1].strip() if text and text.endswith("%") else value)
        if number is None or not Decimal(0) <= number <= Decimal(100):
            problems.append((col.ACCURACY, IMPLAUSIBLE))
        else:
            out.accuracy = number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if (value := need(col.TIME_TAKEN)) is not None:
        out.time_taken_ms = _time_ms(value, milliseconds=milliseconds)
        if out.time_taken_ms is None:
            problems.append((col.TIME_TAKEN, IMPLAUSIBLE))
    if not _blank(raw.get(col.TERMINAL)):
        out.terminal_code = clean(col.TERMINAL, raw[col.TERMINAL], TERMINAL)
    if not _blank(raw.get(col.SCORE)):
        out.score = _bounded(col.SCORE, raw[col.SCORE], Decimal("99999999.99"), problems)
    if not _blank(raw.get(col.SPEED)):
        out.speed = _bounded(col.SPEED, raw[col.SPEED], Decimal("999999.99"), problems)
    if not _blank(raw.get(col.ERRORS)):
        errors = _whole(raw[col.ERRORS])
        if errors is None or not 0 <= errors <= 1_000_000:
            problems.append((col.ERRORS, IMPLAUSIBLE))
        else:
            out.error_count = errors
    if not _blank(raw.get(col.RESULT_ID)):
        out.external_result_id = clean(col.RESULT_ID, raw[col.RESULT_ID], PLAIN)
    return out


def _bounded(name: str, value: object, high: Decimal, problems: list[tuple[str, str]]) -> Decimal | None:
    number = _decimal(value)
    if number is None or not Decimal(0) <= number <= high:
        problems.append((name, IMPLAUSIBLE))
        return None
    return number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _festival_day(value: object, *, date1904: bool, start: date | None) -> int | None:
    number = _decimal(value)
    if number is not None and not isinstance(value, str):
        try:
            if number == number.to_integral_value() and 1 <= number <= 999:
                return int(number)
            if EXCEL_SERIAL_MIN <= number <= EXCEL_SERIAL_MAX:
                epoch = EXCEL_EPOCH_1904 if date1904 else EXCEL_EPOCH
                return _day_of(epoch + timedelta(days=int(number)), start)
        except (Overflow, InvalidOperation, OverflowError):
            return None
        return None
    text = _text(value)
    if text is None:
        return None
    if text.isdigit() and 1 <= int(text) <= 999:
        return int(text)
    match = ISO_DATE.fullmatch(text)
    if match:
        try:
            return _day_of(date(int(match[1]), int(match[2]), int(match[3])), start)
        except ValueError:
            return None
    return None


def _day_of(moment: date, start: date | None) -> int | None:
    if start is None:
        return None
    number = (moment - start).days + 1
    return number if 1 <= number <= 999 else None


def _time_ms(value: object, *, milliseconds: bool) -> int | None:
    try:
        if isinstance(value, str):
            match = CLOCK.fullmatch(value.strip())
            if match:
                hours = int(match[1] or 0)
                minutes = int(match[2])
                seconds = Decimal(match[3])
                total = (Decimal(hours * 3600 + minutes * 60) + seconds) * 1000
            else:
                number = _decimal(value)
                if number is None:
                    return None
                total = number if milliseconds else number * 1000
        else:
            number = _decimal(value)
            if number is None:
                return None
            total = number if milliseconds else number * 1000
        ms = int(total.to_integral_value(rounding=ROUND_HALF_UP))
    except (Overflow, InvalidOperation, OverflowError):
        return None
    return ms if 1 <= ms < MAX_TIME_MS else None
