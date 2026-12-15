"""Input checks for the SideQuest routes. Every value is checked before any query, so a NUL character or a
wrong type is a 400 or a 404, never a 500. Nothing is echoed back (SD-88)."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

from apps.accounts.models import UNIQUE_USER_ID_PATTERN
from apps.events import validation as ev

from . import refs
from .errors import invalid, invalid_many, not_found

NOT_A_FIELD = "Not a field of this request."
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,23}\Z")
SAP_PATTERN = re.compile(r"^[0-9]{8,12}\Z")
UID_PATTERN = re.compile(UNIQUE_USER_ID_PATTERN.replace("$", r"\Z"))
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}\Z")
HANDLE_PATTERN = re.compile(r"^[\x21-\x7e]{1,64}\Z")  # printable ASCII, no spaces (an external handle)
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d\Z")
MAX_INT = 2_147_483_647


def body_of(request, allowed: frozenset[str]) -> dict:
    """The JSON object of a write, with no key outside `allowed`."""
    data = request.data
    if not isinstance(data, dict):
        raise invalid("body", "Send a JSON object.")
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        raise invalid_many({name: NOT_A_FIELD for name in unknown})
    return data


def pk_or_404(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 2**63 - 1:
        raise not_found()
    return value


def session_ref(raw: Any, *, field: str = "session") -> str:
    if not isinstance(raw, str) or not refs.SESSION_PATTERN.fullmatch(raw):
        raise invalid(field, "Send a lab session reference, for example LS-ABCD1234.")
    return raw


def session_ref_or_404(raw: str) -> str:
    if not isinstance(raw, str) or not refs.SESSION_PATTERN.fullmatch(raw):
        raise not_found("There is no such lab session.")
    return raw


def attempt_ref_or_404(raw: str) -> str:
    if not isinstance(raw, str) or not refs.ATTEMPT_PATTERN.fullmatch(raw):
        raise not_found("There is no such attempt.")
    return raw


def result_file_ref_or_404(raw: str) -> str:
    if not isinstance(raw, str) or not refs.RESULT_FILE_PATTERN.fullmatch(raw):
        raise not_found("There is no such result file.")
    return raw


def flag_ref_or_404(raw: str) -> str:
    if not isinstance(raw, str) or not refs.FLAG_PATTERN.fullmatch(raw):
        raise not_found("There is no such flag.")
    return raw


def reversal_due_ref_or_404(raw: str) -> str:
    if not isinstance(raw, str) or not refs.REVERSAL_DUE_PATTERN.fullmatch(raw):
        raise not_found("There is no such reversal-due record.")
    return raw


def stored_file_ref_or_404(raw: str) -> str:
    from apps.files.service import REF_PATTERN

    if not isinstance(raw, str) or not REF_PATTERN.fullmatch(raw):
        raise not_found("There is no such evidence file.")
    return raw


def attempt_version(data: dict, header_value: str | None, *, required: bool = False) -> int | None:
    """Parse optimistic attempt version from body `version` and/or HTTP `If-Match` header."""
    body_ver = whole("version", data["version"], low=1, high=MAX_INT) if "version" in data else None
    header_ver: int | None = None
    if header_value is not None and header_value.strip():
        cleaned = header_value.strip()
        if cleaned.startswith('"') and cleaned.endswith('"') and len(cleaned) >= 2:
            cleaned = cleaned[1:-1]
        if not cleaned.isdigit():
            raise invalid("version", "If-Match must be a positive integer attempt version.")
        header_ver = whole("version", int(cleaned), low=1, high=MAX_INT)
    if body_ver is not None and header_ver is not None and body_ver != header_ver:
        raise invalid("version", "Body version and If-Match header do not match.")
    resolved = body_ver if body_ver is not None else header_ver
    if required and resolved is None:
        raise invalid("version", "Send version or an If-Match header.")
    return resolved


def checkin_ref(raw: Any, *, field: str = "checkin") -> str:
    if not isinstance(raw, str) or not refs.CHECKIN_PATTERN.fullmatch(raw):
        raise invalid(field, "Send a check-in reference, for example LC-ABCD1234.")
    return raw


def idempotency_key(raw: str | None) -> str:
    if raw is None or not KEY_PATTERN.fullmatch(raw):
        raise invalid("idempotency_key", "Send an Idempotency-Key of 8 to 64 letters, digits, - or _.")
    return raw


def whole(path: str, raw: Any, *, low: int, high: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise invalid(path, f"Must be a whole number from {low} to {high}.")
    return raw


def whole_or_null(path: str, raw: Any, *, low: int, high: int) -> int | None:
    return None if raw is None else whole(path, raw, low=low, high=high)


def boolean(path: str, raw: Any) -> bool:
    if not isinstance(raw, bool):
        raise invalid(path, "Must be true or false.")
    return raw


def choice(path: str, raw: Any, allowed: tuple[str, ...]) -> str:
    if not isinstance(raw, str) or raw not in allowed:
        raise invalid(path, f"Must be one of: {', '.join(allowed)}.")
    return raw


def code(path: str, raw: Any) -> str:
    if not isinstance(raw, str) or not CODE_PATTERN.fullmatch(raw):
        raise invalid(
            path, "Must be a code of capital letters, digits and underscores, starting with a letter."
        )
    return raw


def text(path: str, raw: Any, *, high: int, required: bool = True) -> str:
    """Trimmed free text, no control characters (NUL included)."""
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise invalid(path, "Must be text.")
    value = raw.strip()
    if len(value) > high or any(unicodedata.category(ch).startswith("C") for ch in value):
        raise invalid(path, f"At most {high} characters, no control characters.")
    if required and not value:
        raise invalid(path, "This is required.")
    return value


def reason_text(raw: Any, *, required: bool = True) -> str:
    return ev.reason(raw, required=required)


def clock_time(path: str, raw: Any) -> time:
    if not isinstance(raw, str) or not TIME_PATTERN.fullmatch(raw):
        raise invalid(path, "Must be a time as HH:MM in 24-hour format (Asia/Kolkata).")
    return time(int(raw[:2]), int(raw[3:]))


def clock_text(value: time) -> str:
    return value.strftime("%H:%M")


def instant(path: str, raw: Any) -> datetime:
    """An ISO 8601 timestamp with a UTC offset (FR-API-8), stored in UTC."""
    if not isinstance(raw, str) or len(raw) > 40:
        raise invalid(path, "Must be an ISO 8601 date and time with a UTC offset.")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise invalid(path, "Must be an ISO 8601 date and time with a UTC offset.") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise invalid(path, "Must include a UTC offset, for example 2027-02-01T10:00:00+05:30.")
    return parsed.astimezone(UTC)


def decimal_or_null(path: str, raw: Any, *, high: Decimal) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int | float | str):
        raise invalid(path, "Must be a number or null.")
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise invalid(path, "Must be a number or null.") from None
    if not value.is_finite() or value < 0 or value > high or -value.as_tuple().exponent > 2:
        raise invalid(path, f"Must be from 0 to {high} with at most two decimal places.")
    return value


def identity_key(data: dict) -> tuple[str, str]:
    """(key type, normalised value) of the one identifier sent: `sap_id` or `unique_user_id` (FR-SQ-13).
    Exactly one; the value is never echoed back."""
    given = [name for name in ("sap_id", "unique_user_id") if name in data]
    if len(given) != 1:
        raise invalid("sap_id", "Send exactly one of sap_id or unique_user_id.")
    name = given[0]
    raw = data[name]
    if name == "sap_id":
        if not isinstance(raw, str) or not SAP_PATTERN.fullmatch(raw.strip()):
            raise invalid("sap_id", "Send one SAP ID of 8 to 12 digits.")
        return "sap_id", raw.strip()
    if not isinstance(raw, str) or not UID_PATTERN.fullmatch(raw.strip().upper()):
        raise invalid("unique_user_id", "Send one Unique User ID.")
    return "unique_user_id", raw.strip().upper()


def handle(raw: Any, *, field: str = "external_handle") -> str:
    if not isinstance(raw, str) or not HANDLE_PATTERN.fullmatch(raw.strip()):
        raise invalid(field, "Use 1 to 64 printable characters with no spaces.")
    return raw.strip()
