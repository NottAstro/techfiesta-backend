"""The checkout payload (plan sections 5, 12; CK-2, CK-12; FR-REG-1, FR-API-29).

    {"events": [{"event": <slug or retired alias>, "option": <title>?}, ...], "expected_total_amount": int}

Everything here is checked before any query and never gives a 500 (a NUL is a 400 through `clean_text`). The
profile comes from the account, never from the payload. Team keys are the CK-2 interim refusal until 4.6c.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from apps.core.errors import ApiError, ErrorCode
from apps.events.models import MAX_SLUG_LENGTH, SLUG_PATTERN
from apps.festival.registry import ValueProblems, clean_text

MAX_EVENTS = 20
MAX_OPTION_LENGTH = 120
MAX_TOTAL = 43_000_000_000  # 20 events at the largest storable fee
TOP_KEYS = frozenset({"events", "expected_total_amount"})
ENTRY_KEYS = frozenset({"event", "option"})
TEAM_KEYS = frozenset({"team", "members", "mode", "team_name"})
NOT_ACCEPTED = "This field is not accepted."
TEAM_MESSAGE = "Team registration opens with a later release."
_SLUG = re.compile(SLUG_PATTERN)


@dataclass(frozen=True)
class Entry:
    slug: str
    option: str | None


@dataclass(frozen=True)
class Selection:
    entries: tuple[Entry, ...]
    expected_total: int | None


def invalid(errors: dict[str, str], message: str = "The request is invalid.") -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors=errors)


def parse(body: Any, *, require_total: bool) -> Selection:
    """The selection in `body`, or a 400 naming every offending path. `require_total` is true for a submit
    (L6: the participant pays what was shown) and false for the dry run."""
    if not isinstance(body, dict):
        raise invalid({"": "Send a JSON object."}, "Send a JSON object.")
    errors: dict[str, str] = {}
    for key in sorted(set(body) - TOP_KEYS):
        errors[key] = TEAM_MESSAGE if key in TEAM_KEYS else NOT_ACCEPTED
    entries = _entries(body.get("events"), errors)
    total = _total(body, errors, require_total=require_total)
    if errors:
        raise invalid(errors)
    return Selection(tuple(entries), total)


def _entries(raw: Any, errors: dict[str, str]) -> list[Entry]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_EVENTS:
        errors["events"] = f"Choose 1 to {MAX_EVENTS} events."
        return []
    entries: list[Entry] = []
    for index, item in enumerate(raw):
        where = f"events[{index}]"
        if not isinstance(item, dict):
            errors[where] = "Must be an object."
            continue
        for key in sorted(set(item) - ENTRY_KEYS):
            errors[f"{where}.{key}"] = TEAM_MESSAGE if key in TEAM_KEYS else NOT_ACCEPTED
        slug = item.get("event")
        if not isinstance(slug, str) or len(slug) > MAX_SLUG_LENGTH or not _SLUG.fullmatch(slug):
            errors[f"{where}.event"] = "Must be the slug of an event."
            continue
        option = None
        if item.get("option") is not None:
            try:
                option = clean_text(f"{where}.option", item["option"], max_length=MAX_OPTION_LENGTH)
            except ValueProblems as problem:
                errors.update(problem.errors)
                continue
        entries.append(Entry(slug, option))
    return entries


def _total(body: dict, errors: dict[str, str], *, require_total: bool) -> int | None:
    if "expected_total_amount" not in body:
        if require_total:
            errors["expected_total_amount"] = "Send the total you were shown."
        return None
    value = body["expected_total_amount"]
    if type(value) is not int or not 0 <= value <= MAX_TOTAL:
        errors["expected_total_amount"] = f"Must be a whole number of paise from 0 to {MAX_TOTAL}."
        return None
    return value
