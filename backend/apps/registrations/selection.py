"""The checkout payload (plan sections 5, 12; CK-2, CK-12; FR-REG-1, FR-API-29).

    {"events": [{"event": <slug or retired alias>, "option": <title>?,
                 "team": {"name": <2-60 characters>, "members": [{"key": <SAP ID or Unique User
                 ID>}, ...]}?}, ...],
     "expected_total_amount": int}

Everything here is checked before any query and never gives a 500 (a NUL is a 400 through `clean_text`). The
profile comes from the account, never from the payload. 4.6c1 (TM-5, FR-API-21): an entry may carry a `team`
(0 to 99 members, each exactly `{"key": ...}`: a name is never accepted, FR-TEAM-22); whether the event wants
one is judged after resolution. While `features.TEAM_CHECKOUT_ENABLED` is False (review M-3) a `team` stays
the CK-2 interim refusal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from apps.core.errors import ApiError, ErrorCode
from apps.events.models import MAX_SLUG_LENGTH, SLUG_PATTERN
from apps.festival.registry import ValueProblems, clean_text

from . import features, keys

MAX_EVENTS = 20
MAX_OPTION_LENGTH = 120
MAX_TOTAL = 43_000_000_000  # 20 events at the largest storable fee
TOP_KEYS = frozenset({"events", "expected_total_amount"})
ENTRY_KEYS = frozenset({"event", "option", "team"})
TEAM_KEYS = frozenset({"team", "members", "mode", "team_name"})
TEAM_OBJECT_KEYS = frozenset({"name", "members"})
MIN_TEAM_NAME = 2
MAX_TEAM_NAME = 60
MAX_MEMBERS = 99
NOT_ACCEPTED = "This field is not accepted."
TEAM_MESSAGE = "Team registration opens with a later release."
_SLUG = re.compile(SLUG_PATTERN)


@dataclass(frozen=True)
class TeamSpec:
    """The team of an entry as sent: its name and member keys, in order (parsed, unique after normalising)."""

    name: str
    keys: tuple[keys.Key, ...]


@dataclass(frozen=True)
class Entry:
    slug: str
    option: str | None
    team: TeamSpec | None = None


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
        errors[key] = NOT_ACCEPTED  # top-level team keys were never part of the 4.6c1 contract (TM-5)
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
            errors[f"{where}.{key}"] = NOT_ACCEPTED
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
        team = None
        if "team" in item:
            if not features.TEAM_CHECKOUT_ENABLED:
                errors[f"{where}.team"] = TEAM_MESSAGE  # CK-2's interim refusal, until 4.6d flips the flag
                continue
            team = _team(item["team"], f"{where}.team", errors)
            if team is None:
                continue
        entries.append(Entry(slug, option, team))
    return entries


def _team(raw: Any, where: str, errors: dict[str, str]) -> TeamSpec | None:
    """The `team` object of an entry (TM-5, FR-API-21), or None with every offending path in `errors`."""
    if not isinstance(raw, dict):
        errors[where] = "Must be an object."
        return None
    start = len(errors)
    for key in sorted(set(raw) - TEAM_OBJECT_KEYS):
        errors[f"{where}.{key}"] = NOT_ACCEPTED
    name = None
    if "name" not in raw:
        errors[f"{where}.name"] = "A team needs a name."
    else:
        try:
            name = clean_text(f"{where}.name", raw["name"], max_length=MAX_TEAM_NAME)
            if len(name) < MIN_TEAM_NAME:
                errors[f"{where}.name"] = f"Must be at least {MIN_TEAM_NAME} characters."
        except ValueProblems as problem:
            errors.update(problem.errors)
    members = raw.get("members", [])
    parsed: list[keys.Key] = []
    if not isinstance(members, list) or len(members) > MAX_MEMBERS:
        errors[f"{where}.members"] = f"Send a list of 0 to {MAX_MEMBERS} members."
    else:
        seen: set[str] = set()
        for index, member in enumerate(members):
            path = f"{where}.members[{index}]"
            if not isinstance(member, dict):
                errors[path] = "Must be an object."
                continue
            for extra in sorted(set(member) - {"key"}):  # FR-TEAM-22: a member is named by key, never by name
                errors[f"{path}.{extra}"] = NOT_ACCEPTED
            if "key" not in member:
                errors[f"{path}.key"] = keys.KEY_MESSAGE
                continue
            key = keys.parse(member["key"])
            if key is None:
                errors[f"{path}.key"] = keys.KEY_MESSAGE
            elif key.value in seen:
                errors[f"{path}.key"] = "Listed twice."
            else:
                seen.add(key.value)
                parsed.append(key)
    if len(errors) > start or name is None:
        return None
    return TeamSpec(name, tuple(parsed))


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
