"""Request values of the predictions API (plan section 9; TD-14, TD-42). Pure checks: no lock, no query.

Types are strict (nothing is coerced; a boolean is never an integer; a rate is a decimal STRING, never a JSON
number), text reuses 4.3's cleaners, and every refusal names the payload path. A malformed `<ref>` is a 404,
and every value is checked before any query, so a NUL or an oversized value is a 400 or a 404, never a 500.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from apps.core.errors import ApiError, ErrorCode
from apps.events import validation as ev
from apps.festival.registry import ValueProblems

REF_PATTERN = re.compile(r"^PM-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
STAKE_REF_PATTERN = re.compile(r"^PS-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$", re.ASCII)
RATE_PATTERN = re.compile(r"^[0-9]{1,3}\.[0-9]{2}$", re.ASCII)

MAX_COINS = 1_000_000_000  # one ledger amount (FR-LDG-3)
MIN_OUTCOMES, MAX_OUTCOMES = 2, 20
MAX_QUESTION, MAX_LABEL, MAX_TEXT = 300, 120, 2000
MIN_RATE_X100, MAX_RATE_X100 = 1, 10_000
EARLIEST = datetime(2000, 1, 1, tzinfo=UTC)
LATEST = datetime(2100, 1, 1, tzinfo=UTC)
MAX_REVISION = 2_147_483_647

Problems = ev.Problems
not_found = ev.not_found


def invalid(errors: Mapping[str, str], message: str = "The request is invalid.", *, status: int = 400):
    return ev.invalid(errors, message, status=status)


def conflict(path: str, message: str) -> ApiError:
    """409 `VALIDATION_FAILED` with the offending field (CONVENTIONS 3.1: no other code fits)."""
    return ev.field_error(path, message, status=409)


def coded(code: ErrorCode, message: str, *, field: str = "", status: int = 409) -> ApiError:
    return ApiError(code, message, status=status, errors={field: message} if field else {})


def market_ref(raw: Any) -> str:
    """A market reference, else 404: a malformed reference names nothing."""
    if not isinstance(raw, str) or not REF_PATTERN.fullmatch(raw):
        raise not_found("There is no such market.")
    return raw


def request_key(raw: Any) -> str:
    if not isinstance(raw, str) or not KEY_PATTERN.fullmatch(raw):
        raise invalid(
            {"idempotency_key": "An Idempotency-Key of 8 to 64 letters, digits, - or _ is required."}
        )
    return raw


def whole(path: str, raw: Any, *, low: int, high: int) -> int:
    value = ev.integer(path, raw, low=low, high=high)
    assert value is not None  # noqa: S101  (not nullable)
    return value


def rate_x100(path: str, raw: Any) -> int:
    """`"1.50"` is 150. Two decimals exactly, from 0.01 to 100.00; a JSON number is refused (OD-07)."""
    if not isinstance(raw, str) or not RATE_PATTERN.fullmatch(raw):
        raise ValueProblems({path: 'Must be a decimal string such as "1.50" (0.01 to 100.00).'})
    whole_part, _, fraction = raw.partition(".")
    value = int(whole_part) * 100 + int(fraction)
    if not MIN_RATE_X100 <= value <= MAX_RATE_X100:
        raise ValueProblems({path: "Must be from 0.01 to 100.00."})
    return value


def rate_text(value: int) -> str:
    return f"{value // 100}.{value % 100:02d}"


def window_instant(path: str, raw: Any) -> datetime:
    value = ev.instant(path, raw)
    if value is None:
        raise ValueProblems({path: "Required."})
    if not EARLIEST <= value < LATEST:
        raise ValueProblems({path: "Must be from the year 2000 to before 2100."})
    return value


def optional_text(path: str, raw: Any, *, max_length: int = MAX_TEXT) -> str:
    """Multi-line text that may be empty (the market description, a note)."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return ""
    return ev.markdown(path, raw, max_length=max_length)


def reason(raw: Any, *, required: bool, message: str = "A reason is required.") -> str:
    return ev.reason(raw, required=required, message=message)


def object_body(data: Any, allowed: frozenset[str]) -> Mapping[str, Any]:
    if not isinstance(data, dict):
        raise invalid({"body": "Send a JSON object."})
    ev.reject_unknown(data, allowed)
    return data


def ceiling_ok(max_stake: int, rate: int) -> bool:
    """FR-PRD-17 bound: the largest bonus a participant can earn on a market fits one ledger amount."""
    return (max_stake * rate + 99) // 100 <= MAX_COINS


def outcome_rows(path: str, raw: Any, problems: Problems) -> list[tuple[str, int]]:
    """`[{label, bonus_rate}, ...]` for a create or a DRAFT edit: 2 to 20 rows, labels unique ignoring
    case."""
    if not isinstance(raw, list):
        problems.add(path, "Must be a list of outcomes.")
        return []
    if not MIN_OUTCOMES <= len(raw) <= MAX_OUTCOMES:
        problems.add(path, f"A market needs {MIN_OUTCOMES} to {MAX_OUTCOMES} outcomes.")
        return []
    rows: list[tuple[str, int]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        where = f"{path}[{index}]"
        if not isinstance(item, dict):
            problems.add(where, "Must be an object with a label and a bonus_rate.")
            continue
        extra = sorted(set(item) - {"label", "bonus_rate"})
        for name in extra:
            problems.add(f"{where}.{name}", ev.NOT_ACCEPTED)
        label = problems.run(ev.text, f"{where}.label", item.get("label"), max_length=MAX_LABEL)
        rate = problems.run(rate_x100, f"{where}.bonus_rate", item.get("bonus_rate"))
        if label is not None:
            if label.casefold() in seen:
                problems.add(f"{where}.label", "Each outcome needs its own label.")
            seen.add(label.casefold())
        if label is not None and rate is not None and not extra:
            rows.append((label, rate))
    return rows if len(rows) == len(raw) else []


def rate_rows(path: str, raw: Any, problems: Problems) -> dict[int, int]:
    """`[{outcome, bonus_rate}, ...]` for a rate change while OPEN: position to new rate."""
    if not isinstance(raw, list) or not raw:
        problems.add(path, "Must be a list of outcomes with their new rates.")
        return {}
    rows: dict[int, int] = {}
    for index, item in enumerate(raw):
        where = f"{path}[{index}]"
        if not isinstance(item, dict):
            problems.add(where, "Must be an object with an outcome and a bonus_rate.")
            continue
        for name in sorted(set(item) - {"outcome", "bonus_rate"}):
            problems.add(f"{where}.{name}", ev.NOT_ACCEPTED)
        position = problems.run(ev.integer, f"{where}.outcome", item.get("outcome"), low=1, high=MAX_OUTCOMES)
        rate = problems.run(rate_x100, f"{where}.bonus_rate", item.get("bonus_rate"))
        if position is not None and rate is not None:
            if position in rows:
                problems.add(f"{where}.outcome", "Each outcome appears once.")
            rows[position] = rate
    return rows


def boolean_filter(request, name: str) -> bool | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if raw not in ("true", "false"):
        raise invalid({name: "Use true or false."})
    return raw == "true"


def enum_filter(request, name: str, allowed: tuple[str, ...]) -> str | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if raw not in allowed:
        raise invalid({name: "Use one of: " + ", ".join(allowed) + "."})
    return raw


def positive_filter(request, name: str) -> int | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if not raw.isascii() or not raw.isdigit() or not 1 <= int(raw) <= ev.MAX_STORABLE:
        raise invalid({name: "Must be a positive whole number."})
    return int(raw)
