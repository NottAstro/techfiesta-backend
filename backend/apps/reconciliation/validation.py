# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""Input checks for the reconciliation routes (every value is checked before any query)."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Any

from .errors import invalid, invalid_many, not_found
from .types import KEY_PATTERN, LEDGER_REF_PATTERN, ORDER_REF_PATTERN, PAYMENT_REF_PATTERN, REF_PATTERN

NOT_A_FIELD = "Not a field of this request."
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}\Z", re.ASCII)
MIN_REASON, MAX_REASON = 10, 500
REASON_HINT = "Do not enter personal or health data."


def body_of(request, allowed: frozenset[str]) -> dict:
    """The JSON object of a write, with no key outside `allowed`."""
    data = request.data
    if not isinstance(data, dict):
        raise invalid("body", "Send a JSON object.")
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        raise invalid_many({name: NOT_A_FIELD for name in unknown})
    return data


def idempotency_key(raw: str | None) -> str:
    if raw is None or not KEY_PATTERN.fullmatch(raw):
        raise invalid("idempotency_key", "Send an Idempotency-Key of 8 to 64 letters, digits, - or _.")
    return raw


def reason(raw: object, *, field: str = "reason") -> str:
    """Staff text kept with the record: 10 to 500 characters, no control character (ED-C1: no personal or
    health data; the form says so)."""
    if not isinstance(raw, str):
        raise invalid(field, f"A reason of {MIN_REASON} to {MAX_REASON} characters is required.")
    value = raw.strip()
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise invalid(field, "No control characters.")
    if not MIN_REASON <= len(value) <= MAX_REASON:
        raise invalid(
            field, f"A reason of {MIN_REASON} to {MAX_REASON} characters is required. {REASON_HINT}"
        )
    return value


def run_ref_or_404(value: str) -> str:
    if not isinstance(value, str) or not REF_PATTERN.fullmatch(value):
        raise not_found()
    return value


def payment_ref_or_404(value: str) -> str:
    if not isinstance(value, str) or not PAYMENT_REF_PATTERN.fullmatch(value):
        raise not_found()
    return value


def order_ref(raw: str | None, field: str = "after") -> str | None:
    if raw is None or raw == "":
        return None
    if not ORDER_REF_PATTERN.fullmatch(raw):
        raise invalid(field, "Must be an order reference.")
    return raw


def ledger_ref(raw: str | None, field: str = "after") -> str | None:
    if raw is None or raw == "":
        return None
    if not LEDGER_REF_PATTERN.fullmatch(raw):
        raise invalid(field, "Must be a transaction reference.")
    return raw


def day(path: str, raw: Any) -> date:
    if not isinstance(raw, str) or not DATE_PATTERN.fullmatch(raw):
        raise invalid(path, "Must be a date as YYYY-MM-DD.")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise invalid(path, "Must be a real date as YYYY-MM-DD.") from None


def whole(path: str, raw: Any, *, low: int, high: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise invalid(path, f"Must be a whole number from {low} to {high}.")
    return raw


def page_number(raw: str | None) -> int:
    if raw is None or raw == "":
        return 1
    if not raw.isascii() or not raw.isdigit() or not 1 <= int(raw) <= 100_000:
        raise invalid("page", "Must be a whole number of at least 1.")
    return int(raw)
