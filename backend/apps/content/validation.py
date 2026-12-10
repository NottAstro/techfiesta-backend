"""Request values of the content API (plan §8, §9; CS-13 to CS-15, M-5; TD-14, TD-35, TD-42).

Pure checks that need no lock and no database. Types are strict (nothing is coerced; a boolean is never an
integer), single-line text reuses 4.1's `clean_text`, Markdown reuses 4.3's `markdown` (SD-108 (2): stored as
source, never HTML), and every refusal names the payload path (FR-API-4). Existence checks, the uniqueness of
names and every rule that needs a lock are the services'.

The Markdown link scan (CS-14, M-5) moved to `apps.events.markdown` in 4.2b (EF-15, M-1), because the event
and exhibit descriptions need it and `events` cannot import `content`. Every moved name is re-exported below,
explicitly, so this module's behaviour and 4.2a's tests are unchanged, with one deliberate exception: the
scan is now bounded, so a FAQ answer or a speaker biography with more than 200 link candidates is refused
(4.2b L-6; recorded in TD-51)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from apps.events import validation as v

# isort: off
# 4.2b M-1: moved to `events.markdown`; every name is re-exported (`X as X`) so the 4.2a names keep working.
from apps.events.markdown import (
    BARE_MESSAGE as BARE_MESSAGE,
    IMAGE_MESSAGE as IMAGE_MESSAGE,
    LINK_MESSAGE as LINK_MESSAGE,
    LINK_SPACE_MESSAGE as LINK_SPACE_MESSAGE,
    MALFORMED_MESSAGE as MALFORMED_MESSAGE,
    REFERENCE_MESSAGE as REFERENCE_MESSAGE,
    checked_markdown as checked_markdown,
    destination_problem as destination_problem,
    link_problem as link_problem,
)

# isort: on
from apps.festival import registry
from apps.festival.registry import ValueProblems, clean_https_url

from .models import MAX_DISPLAY_ORDER, SpeakerKind

MAX_KEYWORDS = 30
MAX_KEYWORD_LENGTH = 50
MAX_ANSWER = 5000
MAX_BIOGRAPHY = 5000
MAX_TIER_DESCRIPTION = 1000
MAX_QUESTION = 300
MAX_CATEGORY = 60

TIER_FIELDS = frozenset({"name", "description", "display_order"})
SPONSOR_FIELDS = frozenset({"name", "tier_id", "website_url", "display_order", "is_active"})
SPEAKER_FIELDS = frozenset(
    {
        "kind",
        "name",
        "title",
        "organisation",
        "biography",
        "event_id",
        "session_title",
        "session_time",
        "display_order",
        "is_active",
    }
)
FAQ_FIELDS = frozenset({"question", "answer", "keywords", "category", "display_order", "is_published"})

# --- field parsers ---------------------------------------------------------------------------------------


def category(path: str, raw: Any) -> str:
    """0 to 60 characters, single line, inner spaces collapsed."""
    value = v.optional_text(path, raw, max_length=MAX_CATEGORY)
    return " ".join(value.split())


def category_filter(raw: str | None) -> str | None:
    """The `?category=` list filter: at most 60 characters and no control or format characters (a NUL reaching
    PostgreSQL would be a 500, review H M1 and B L-1). 400 with `errors.category` otherwise."""
    if raw is None:
        return None
    if len(raw) > MAX_CATEGORY:
        raise v.field_error("category", f"At most {MAX_CATEGORY} characters.")
    if registry.has_control_characters(raw):
        raise v.field_error("category", "Must not contain control characters.")
    return raw


def website_url(path: str, raw: Any) -> str | None:
    return None if raw is None else clean_https_url(path, raw)


def keywords(path: str, raw: Any) -> list[str]:
    """A list of 0 to 30 keywords: each 1 to 50 characters, single line, trimmed, inner spaces collapsed,
    distinct ignoring case. Errors are keyed `keywords[i]` (CS-15)."""
    if not isinstance(raw, list):
        raise ValueProblems({path: "Must be a list of keywords."})
    if len(raw) > MAX_KEYWORDS:
        raise ValueProblems({path: f"At most {MAX_KEYWORDS} keywords."})
    errors: dict[str, str] = {}
    cleaned: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        where = f"{path}[{index}]"
        try:
            word = " ".join(registry.clean_text(where, entry, max_length=MAX_KEYWORD_LENGTH).split())
        except ValueProblems as problem:
            errors.update(problem.errors)
            continue
        if word.casefold() in seen:
            errors[where] = "Keywords must be different, ignoring case."
            continue
        seen.add(word.casefold())
        cleaned.append(word)
    if errors:
        raise ValueProblems(errors)
    return cleaned


def integer_id(path: str, raw: Any) -> int:
    return v.integer(path, raw, low=1, high=v.MAX_STORABLE)  # type: ignore[return-value]


# --- entity parsers (one per resource; `creating` makes the required fields required) -------------


def _collect(data: Mapping[str, Any], allowed: frozenset[str], required: tuple[str, ...], creating: bool):
    problems = v.Problems()
    for name in sorted(set(data) - allowed):
        problems.add(name, v.NOT_ACCEPTED)
    if creating:
        for name in required:
            if name not in data:
                problems.add(name, "This field is required.")
    return problems


def parse_tier(data: Mapping[str, Any], *, creating: bool) -> dict[str, Any]:
    problems = _collect(data, TIER_FIELDS, ("name",), creating)
    values: dict[str, Any] = {}
    run = problems.run
    if "name" in data:
        values["name"] = run(v.text, "name", data["name"], max_length=100)
    if "description" in data:
        values["description"] = run(
            v.markdown, "description", data["description"], max_length=MAX_TIER_DESCRIPTION
        )
    if "display_order" in data:
        values["display_order"] = run(
            v.integer, "display_order", data["display_order"], low=0, high=MAX_DISPLAY_ORDER
        )
    problems.check()
    return values


def parse_sponsor(data: Mapping[str, Any], *, creating: bool) -> dict[str, Any]:
    problems = _collect(data, SPONSOR_FIELDS, ("name", "tier_id"), creating)
    values: dict[str, Any] = {}
    run = problems.run
    if "name" in data:
        values["name"] = run(v.text, "name", data["name"], max_length=200)
    if "tier_id" in data:
        values["tier_id"] = run(integer_id, "tier_id", data["tier_id"])
    if "website_url" in data:
        values["website_url"] = run(website_url, "website_url", data["website_url"])
    if "display_order" in data:
        values["display_order"] = run(
            v.integer, "display_order", data["display_order"], low=0, high=MAX_DISPLAY_ORDER
        )
    if "is_active" in data:
        values["is_active"] = run(v.boolean, "is_active", data["is_active"])
    problems.check()
    return values


def parse_speaker(data: Mapping[str, Any], *, creating: bool) -> dict[str, Any]:
    problems = _collect(data, SPEAKER_FIELDS, ("kind", "name"), creating)
    values: dict[str, Any] = {}
    run = problems.run
    if "kind" in data:
        values["kind"] = run(v.choice, "kind", data["kind"], tuple(SpeakerKind.values))
    if "name" in data:
        values["name"] = run(v.text, "name", data["name"], max_length=200)
    for name in ("title", "organisation", "session_title"):
        if name in data:
            values[name] = run(v.optional_text, name, data[name], max_length=200)
    if "biography" in data:
        values["biography"] = run(checked_markdown, "biography", data["biography"], max_length=MAX_BIOGRAPHY)
    if "event_id" in data:
        values["event_id"] = (
            None if data["event_id"] is None else run(integer_id, "event_id", data["event_id"])
        )
    if "session_time" in data:
        values["session_time"] = run(v.instant, "session_time", data["session_time"])
    if "display_order" in data:
        values["display_order"] = run(
            v.integer, "display_order", data["display_order"], low=0, high=MAX_DISPLAY_ORDER
        )
    if "is_active" in data:
        values["is_active"] = run(v.boolean, "is_active", data["is_active"])
    problems.check()
    return values


def parse_faq(data: Mapping[str, Any], *, creating: bool) -> dict[str, Any]:
    problems = _collect(data, FAQ_FIELDS, ("question", "answer"), creating)
    values: dict[str, Any] = {}
    run = problems.run
    if "question" in data:
        values["question"] = run(v.text, "question", data["question"], max_length=MAX_QUESTION)
    if "answer" in data:
        values["answer"] = run(
            checked_markdown, "answer", data["answer"], max_length=MAX_ANSWER, required=True
        )
    if "keywords" in data:
        values["keywords"] = run(keywords, "keywords", data["keywords"])
    if "category" in data:
        values["category"] = run(category, "category", data["category"])
    if "display_order" in data:
        values["display_order"] = run(
            v.integer, "display_order", data["display_order"], low=0, high=MAX_DISPLAY_ORDER
        )
    if "is_published" in data:
        values["is_published"] = run(v.boolean, "is_published", data["is_published"])
    problems.check()
    return values
