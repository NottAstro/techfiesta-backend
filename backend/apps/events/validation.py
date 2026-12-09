"""Request values of the events API (plan §9; TD-14 precedent: storage and technical bounds only).

Pure checks that need no lock and no database: types are strict (nothing is coerced; a boolean is never an
integer), text reuses 4.1's `clean_text` (TD-35 rules), and every refusal names the payload path (FR-API-4).
Cross-field rules, existence checks and state rules are the services', under their locks.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from typing import Any

from apps.core.errors import ApiError, ErrorCode
from apps.festival.registry import ALLOWED_FORMAT_CHARACTERS, ValueProblems, clean_text

MAX_STORABLE = 2_147_483_647  # the PostgreSQL `integer` range: a storage limit, not a business rule
MAX_REASON_LENGTH = 2000  # SD-93 guidance
MAX_SEARCH_LENGTH = 100  # the `q` list filter (4.3 security review L-1)
MULTILINE_WHITESPACE = frozenset({chr(10), chr(9)})  # newline and tab: allowed in reasons
MAX_DESCRIPTION_LENGTH = 10_000  # E-22
MAX_DISPLAY_ORDER = 100_000
MAX_TEAM_SIZE = 100  # service-only (H L-4)
MAX_CAPACITY = 100_000
MAX_OPTIONS = 30
MAX_TITLE = 200
MAX_CLUB = 200
MAX_OPTION_TITLE = 120
NOT_ACCEPTED = "This field is not accepted."
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
NO_CHANGE_MESSAGE = "The request changes nothing."


def invalid(errors: Mapping[str, str], message: str = "The request is invalid.", *, status: int = 400):
    """An `ApiError` (VALIDATION_FAILED) carrying per-path messages."""
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=status, errors=dict(errors))


def field_error(path: str, message: str, *, status: int = 400) -> ApiError:
    return invalid({path: message}, message, status=status)


def not_found(message: str) -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404)


def forbidden(message: str) -> ApiError:
    return ApiError(ErrorCode.FORBIDDEN, message, status=403)


@dataclass
class Problems:
    """Collects refusals so one response names every field at fault; `check` raises when any exist."""

    errors: dict[str, str] = field(default_factory=dict)

    def add(self, path: str, message: str) -> None:
        self.errors.setdefault(path, message)

    def run(self, parse: Callable[..., Any], *args, **kwargs) -> Any:
        """Call a parser that raises `ValueProblems`; return its value, or None after recording it."""
        try:
            return parse(*args, **kwargs)
        except ValueProblems as problem:
            for path, message in problem.errors.items():
                self.add(path, message)
            return None

    def check(self, message: str = "The request is invalid.") -> None:
        if self.errors:
            raise invalid(self.errors, message)


def text(path: str, raw: Any, *, max_length: int) -> str:
    return clean_text(path, raw, max_length=max_length)


def optional_text(path: str, raw: Any, *, max_length: int) -> str:
    """Single-line text that may be empty (organising club)."""
    if isinstance(raw, str) and not raw.strip():
        return ""
    return clean_text(path, raw, max_length=max_length)


def markdown(path: str, raw: Any, *, max_length: int = MAX_DESCRIPTION_LENGTH) -> str:
    """Markdown source (E-22): line breaks and tabs are allowed, every other control character is not."""
    if not isinstance(raw, str):
        raise ValueProblems({path: "Must be text."})
    value = raw.replace("\r\n", "\n").strip()
    if len(value) > max_length:
        raise ValueProblems({path: f"Must be at most {max_length} characters."})
    for ch in value:
        if ch in ("\n", "\t"):
            continue
        category = unicodedata.category(ch)
        if category == "Cn":
            raise ValueProblems({path: "Contains a character this server does not recognise yet."})
        if category in ("Zl", "Zp") or (category.startswith("C") and ch not in ALLOWED_FORMAT_CHARACTERS):
            raise ValueProblems({path: "Must not contain control characters other than line breaks."})
    return value


def integer(path: str, raw: Any, *, low: int, high: int, nullable: bool = False) -> int | None:
    if raw is None and nullable:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueProblems({path: "Must be a whole number."})
    if not low <= raw <= high:
        raise ValueProblems({path: f"Must be a whole number from {low} to {high}."})
    return raw


def boolean(path: str, raw: Any) -> bool:
    if not isinstance(raw, bool):
        raise ValueProblems({path: "Must be true or false."})
    return raw


def choice(path: str, raw: Any, allowed: tuple[str, ...]) -> str:
    if not isinstance(raw, str) or raw not in allowed:
        raise ValueProblems({path: f"Must be one of: {', '.join(allowed)}."})
    return raw


def instant(path: str, raw: Any) -> datetime | None:
    """An ISO 8601 timestamp with an offset, or null (FR-API-8). Stored in UTC."""
    if raw is None:
        return None
    if not isinstance(raw, str) or len(raw) > 40:
        raise ValueProblems({path: "Must be an ISO 8601 date and time with a UTC offset, or null."})
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise ValueProblems({path: "Must be an ISO 8601 date and time with a UTC offset, or null."}) from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueProblems({path: "Must include a UTC offset, for example 2027-02-01T10:00:00+05:30."})
    return parsed.astimezone(UTC)


def clock(path: str, raw: Any) -> time:
    if not isinstance(raw, str) or not TIME_PATTERN.match(raw):
        raise ValueProblems({path: "Must be a time as HH:MM in 24-hour format."})
    return time(int(raw[:2]), int(raw[3:]))


def clock_text(value: time | None) -> str | None:
    return None if value is None else value.strftime("%H:%M")


def _forbidden_in_multiline(ch: str) -> bool:
    """A control or format character other than newline, tab and the zero-width (non-)joiner (TD-35)."""
    allowed = ch in MULTILINE_WHITESPACE or ch in ALLOWED_FORMAT_CHARACTERS
    return unicodedata.category(ch).startswith("C") and not allowed


def search_term(raw: str | None) -> str:
    """The `q` list filter: trimmed, at most 100 characters, no control characters (4.3 security review
    L-1: a NUL reaching PostgreSQL would be a 500)."""
    value = (raw or "").strip()
    if len(value) > MAX_SEARCH_LENGTH:
        raise field_error("q", f"At most {MAX_SEARCH_LENGTH} characters.")
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise field_error("q", "Must not contain control characters.")
    return value


def reason(raw: Any, *, required: bool, message: str = "A reason is required.") -> str:
    """The reason as stored: trimmed, at most 2,000 characters; refused when required and blank."""
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise field_error("reason", "Must be text.")
    value = raw.strip()
    if len(value) > MAX_REASON_LENGTH:
        raise field_error("reason", f"At most {MAX_REASON_LENGTH} characters.")
    if any(_forbidden_in_multiline(ch) for ch in value):  # 4.3 security review L-1: NUL would be a 500
        raise field_error("reason", "Must not contain control characters.")
    if required and not value:
        raise field_error("reason", message)
    return value


def reject_unknown(data: Mapping[str, Any], allowed: set[str] | frozenset[str]) -> None:
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise invalid({name: NOT_ACCEPTED for name in unknown})
