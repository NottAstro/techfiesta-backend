"""Request values of the results API (plan 4.6f RF-6, RF-19). Pure checks, no lock and no read: a bad shape is
400 before anything about an entrant is read; refs are matched by pattern (a NUL or a non-ASCII character
fails
the pattern, never the database); arrays are bounded before they are walked."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from apps.core.errors import ApiError
from apps.events import validation as events_validation
from apps.festival.registry import ValueProblems
from apps.registrations import refs as registration_refs

invalid = events_validation.invalid
field_error = events_validation.field_error
not_found = events_validation.not_found
forbidden = events_validation.forbidden

MAX_PLACEMENTS = 50
MAX_NOTES = 1000
MAX_REASON = 500  # the CHECK of `results_result_reason_shape`
MAX_REVISION = 1_000_000
MAX_REWARD = 1_000_000_000
MAX_SEARCH = 100


def _only(data: Any, allowed: set[str]) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise invalid({"body": "Send a JSON object."})
    events_validation.reject_unknown(data, allowed)
    return data


def _int(path: str, raw: Any, *, low: int, high: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise field_error(path, f"Must be a whole number from {low} to {high}.")
    return raw


def reason(raw: Any) -> str:
    value = events_validation.reason(raw, required=True, message="A reason is required.")
    if len(value) > MAX_REASON:
        raise field_error("reason", f"At most {MAX_REASON} characters.")
    return value


def submit_body(data: Any) -> dict:
    """`expected_revision` (0 for the first submission), `placements` (at most 50 `{position, registration}`
    or `{position, team}`), optional `notes`, and `reason` (required on every revision, SD-106 (6))."""
    body = _only(data, {"expected_revision", "placements", "notes", "reason"})
    problems = events_validation.Problems()
    parsed: dict = {}
    try:
        parsed["expected_revision"] = _int(
            "expected_revision", body.get("expected_revision"), low=0, high=MAX_REVISION
        )
    except ApiError as refused:
        problems.add("expected_revision", refused.errors["expected_revision"])
    raw = body.get("placements")
    placements: list[dict] = []
    if not isinstance(raw, list):
        problems.add("placements", "Send a list of placements (it may be empty).")
    elif len(raw) > MAX_PLACEMENTS:
        problems.add("placements", f"At most {MAX_PLACEMENTS} placements.")
    else:
        for index, item in enumerate(raw):
            path = f"placements[{index}]"
            if not isinstance(item, Mapping):
                problems.add(path, "Send an object with a position and an entrant.")
                continue
            unknown = sorted(set(item) - {"position", "registration", "team"})
            for name in unknown:
                problems.add(f"{path}.{name}", events_validation.NOT_ACCEPTED)
            position = item.get("position")
            if (
                isinstance(position, bool)
                or not isinstance(position, int)
                or not 1 <= position <= MAX_PLACEMENTS
            ):
                problems.add(f"{path}.position", f"Must be a whole number from 1 to {MAX_PLACEMENTS}.")
            has_reg = "registration" in item
            has_team = "team" in item
            if has_reg and has_team:
                problems.add(path, "Send either a registration or a team reference, not both.")
            elif has_team:
                ref = item.get("team")
                if not isinstance(ref, str) or not registration_refs.TEAM_PATTERN.fullmatch(ref):
                    problems.add(f"{path}.team", "A valid team reference is required.")
                placements.append({"position": position, "team": ref})
            else:
                ref = item.get("registration")
                if not isinstance(ref, str) or not registration_refs.REGISTRATION_PATTERN.fullmatch(ref):
                    problems.add(f"{path}.registration", "A valid registration reference is required.")
                placements.append({"position": position, "registration": ref})
    try:
        notes_raw = body.get("notes", "")
        parsed["notes"] = (
            "" if notes_raw is None else events_validation.markdown("notes", notes_raw, max_length=MAX_NOTES)
        )
    except ValueProblems as refused:
        problems.add("notes", refused.errors.get("notes", "Invalid notes."))
    try:
        parsed["reason"] = reason(body.get("reason"))
    except ApiError as refused:
        problems.add("reason", refused.errors["reason"])
    problems.check()
    # Shape-level rules that need no read (B-1, B-2): positions unique and contiguous from 1, homogeneous
    # entrant kind, and each entrant appears only once.
    positions = sorted(p["position"] for p in placements)
    if positions != list(range(1, len(placements) + 1)):
        problems.add("placements", "Positions must be unique and run 1, 2, 3 ... with no gap (no ties).")
    kinds = {"team" if "team" in p else "registration" for p in placements}
    if len(kinds) > 1:
        problems.add("placements", "Placements cannot mix registrations and teams.")
    refs = [p.get("team") or p.get("registration") for p in placements]
    if len(set(refs)) != len(refs):
        problems.add("placements", "An entrant may appear only once.")
    if not placements and not parsed["notes"].strip():
        problems.add("notes", "Say why there are no placings (for example a workshop).")
    problems.check()
    parsed["placements"] = sorted(placements, key=lambda p: p["position"])
    return parsed


def finalise_body(data: Any) -> dict:
    body = _only(data, {"expected_revision", "expected_reward", "reason"})
    problems = events_validation.Problems()
    parsed: dict = {}
    for name, low, high in (
        ("expected_revision", 1, MAX_REVISION),
        ("expected_reward", 0, MAX_REWARD),
    ):
        try:
            parsed[name] = _int(name, body.get(name), low=low, high=high)
        except ApiError as refused:
            problems.add(name, refused.errors[name])
    try:
        parsed["reason"] = reason(body.get("reason"))
    except ApiError as refused:
        problems.add("reason", refused.errors["reason"])
    problems.check()
    return parsed


def reason_only_body(data: Any) -> dict:
    """Unfinalise, settle and unsettle: a reason and nothing else."""
    body = _only(data, {"reason"})
    return {"reason": reason(body.get("reason"))}


def search(raw: str | None) -> str:
    from apps.registrations import staff

    return staff.parse_search(raw)
