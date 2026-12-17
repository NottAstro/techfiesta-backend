"""Input checks for the accommodation routes (plan section 11; TD-14, TD-35, TD-42, TD-49 (c)).

Every value is checked before any query, so a NUL character or a wrong type is a 400 or a 404, never a 500.
Nothing is echoed back."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, time
from typing import Any

from apps.accounts.models import UNIQUE_USER_ID_PATTERN
from apps.events import validation as ev

from . import wording
from .errors import invalid, invalid_many, not_found
from .types import CODE_PATTERN, KEY_PATTERN, REF_PATTERN, SAP_PATTERN

DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}\Z", re.ASCII)
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d\Z", re.ASCII)
UID_PATTERN = re.compile(UNIQUE_USER_ID_PATTERN.replace("$", r"\Z"))
NOT_A_FIELD = "Not a field of this request."
MAX_SEARCH = 64


def body_of(request, allowed: frozenset[str]) -> dict:
    """The JSON object of a write, with no key outside `allowed` (AT-ACM-04, AT-ACM-16)."""
    data = request.data
    if not isinstance(data, dict):
        raise invalid("body", "Send a JSON object.")
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        raise invalid_many({name: NOT_A_FIELD for name in unknown})
    return data


def ref_or_404(value: str) -> str:
    if not isinstance(value, str) or not REF_PATTERN.fullmatch(value):
        raise not_found()
    return value


def code_or_404(value: str) -> str:
    if not isinstance(value, str) or not CODE_PATTERN.fullmatch(value):
        raise not_found("There is no such gender option.")
    return value


def code(path: str, raw: Any) -> str:
    if not isinstance(raw, str) or not CODE_PATTERN.fullmatch(raw):
        raise invalid(path, "Must be a code of capital letters, digits and underscores.")
    return raw


def idempotency_key(raw: str | None) -> str:
    if raw is None or not KEY_PATTERN.fullmatch(raw):
        raise invalid("idempotency_key", "Send an Idempotency-Key of 8 to 64 letters, digits, - or _.")
    return raw


def day(path: str, raw: Any) -> date:
    if not isinstance(raw, str) or not DATE_PATTERN.fullmatch(raw):
        raise invalid(path, "Must be a date as YYYY-MM-DD.")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise invalid(path, "Must be a real date as YYYY-MM-DD.") from None


def clock_time(path: str, raw: Any) -> time:
    if not isinstance(raw, str) or not TIME_PATTERN.fullmatch(raw):
        raise invalid(path, "Must be a time as HH:MM, 00:00 to 23:59.")
    return time.fromisoformat(raw)


def whole(path: str, raw: Any, *, low: int, high: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise invalid(path, f"Must be a whole number from {low} to {high}.")
    return raw


def identity(raw: Any) -> tuple[str, str]:
    """(kind, normalised value) of a person named by SAP ID or Unique User ID (FR-ACM-4); never a name."""
    if isinstance(raw, str) and len(raw) <= 32:
        if SAP_PATTERN.fullmatch(raw):
            return "SAP", raw
        upper = raw.upper()
        if UID_PATTERN.fullmatch(upper):
            return "UUID", upper
    raise invalid("others", "Name each person by SAP ID or Unique User ID, never by name.")


def reason_text(raw: Any, *, required: bool = True) -> str:
    """A reason: the shared checks (trimmed, at most 2,000 characters, no control characters) and, for a
    rejection, no refund wording (FR-ACM-16, FR-ACM-19)."""
    value = ev.reason(raw, required=required)
    if wording.money_back_wording(value):
        raise invalid("reason", "Must not state or imply that money will be returned.")
    return value


PURPOSES = ("EMERGENCY", "ACCOMMODATION_OPERATIONS")
MAX_NOTE = 120  # review M-4: a short reason, never a place for health details


def purpose(raw: object) -> str:
    """The reason an Admin reads welfare data (owner access policy): required, one of two."""
    if raw not in PURPOSES:
        raise invalid("purpose", "State the purpose: EMERGENCY or ACCOMMODATION_OPERATIONS.")
    return raw  # type: ignore[return-value]


def note(raw: object, *, field: str = "note", required: bool = False, high: int = MAX_NOTE) -> str:
    """Free audit text: trimmed, at most `high` characters, no control characters (NUL included)."""
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise invalid(field, "Must be text.")
    value = raw.strip()
    if len(value) > high or any(unicodedata.category(ch).startswith("C") for ch in value):
        raise invalid(field, f"At most {high} characters, no control characters.")
    if required and not value:
        raise invalid(field, "This is required.")
    return value


def unique_user_id(raw: object, field: str = "uid") -> str:
    from .types import UNIQUE_USER_ID_REGEX

    if not isinstance(raw, str) or not UNIQUE_USER_ID_REGEX.fullmatch(raw.upper()):
        raise invalid(field, "Send one Unique User ID.")
    return raw.upper()


def search_term(raw: str | None) -> str:
    if raw is None:
        return ""
    value = raw.strip()
    if len(value) > MAX_SEARCH or any(unicodedata.category(ch).startswith("C") for ch in value):
        raise invalid("q", f"At most {MAX_SEARCH} characters, no control characters.")
    return value


def page_number(name: str, raw: str | None) -> None:
    if raw is not None and (len(raw) > 6 or not raw.isascii() or not raw.isdigit() or int(raw) < 1):
        raise invalid(name, "Must be a positive whole number.")
