"""Request values of the content API (plan §8, §9; CS-13 to CS-15, M-5; TD-14, TD-35, TD-42).

Pure checks that need no lock and no database. Types are strict (nothing is coerced; a boolean is never an
integer), single-line text reuses 4.1's `clean_text`, Markdown reuses 4.3's `markdown` (SD-108 (2): stored as
source, never HTML), and every refusal names the payload path (FR-API-4). Existence checks, the uniqueness of
names and every rule that needs a lock are the services'.

The Markdown link scan (CS-14, M-5) is defence in depth beyond Team A's rendering with raw HTML disabled:
every destination, in an inline link, an angle-bracket destination, an autolink or a reference definition
anywhere (block quotes and list items included), is normalised first (HTML entities decoded, backslash escapes
removed, ASCII whitespace and control characters stripped, case folded) and must then be `https://` (TD-35) or
`mailto:` with an address. Markdown images (`![`) are refused. Raw HTML is not scanned: it is disabled at
rendering."""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from apps.events import validation as v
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

LINK_MESSAGE = "Links must start with https:// or mailto: (a web address or an email address)."
REFERENCE_MESSAGE = (
    'Text such as "[Note]: ..." is read as a link definition, so an https:// or mailto: link must follow '
    'the colon. Write "Note: ..." instead.'
)
IMAGE_MESSAGE = "Images are not accepted in this text."
LINK_SPACE_MESSAGE = "A link must not contain spaces or control characters."

_BACKSLASH_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_MAILTO = re.compile(
    r"mailto:[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}"
    r"(?:\?[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]*)?",
    re.IGNORECASE,
)
# Every `<scheme:` is an autolink candidate, closed or not; the destination runs to a control character, a
# space,
# `<` or `>` (NOT `\s`: a no-break space must not end it, review H M2).
_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9+.\-]{1,31}:[^\x00-\x20<>]*)")
# GFM bare links: `http://` and `www.` at the start of a word. A bare `https://` URL stays allowed.
_BARE_LINK = re.compile(r"(?<![\w/@.\-])(?:http://|www\.)", re.IGNORECASE)
BARE_MESSAGE = "Write web addresses starting with https://."
MALFORMED_MESSAGE = "A link destination is not closed or its parentheses do not balance."


def _scan_inline(text: str) -> list[str | None]:
    """The destination of EVERY `](` in `text` (never skipping past a candidate): `<...>` read to its `>`,
    otherwise to the first whitespace or the `)` that closes it, with balanced parentheses part of the
    destination. `None` marks a destination that is not terminated or whose parentheses do not balance."""
    found: list[str | None] = []
    at = text.find("](")
    while at >= 0:
        i = at + 2
        while i < len(text) and text[i] in " \t\r\n":
            i += 1
        if i < len(text) and text[i] == "<":
            end = text.find(">", i + 1)
            found.append(None if end < 0 else text[i + 1 : end])
        else:
            depth, j = 0, i
            while j < len(text):
                ch = text[j]
                if ch in " \t\r\n":
                    break
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    if depth == 0:
                        break
                    depth -= 1
                j += 1
            found.append(text[i:j] if depth == 0 else None)
        at = text.find("](", at + 1)
    return found


def _reference_destinations(text: str) -> list[str | None]:
    """The token after EVERY `]:`, whatever the label looks like (escaped `]`, a label across lines, a
    footnote, a position inside a quote or list item): it may be a reference definition for some renderer."""
    found: list[str | None] = []
    at = text.find("]:")
    while at >= 0:
        rest = text[at + 2 :].lstrip()
        if rest.startswith("<"):
            end = rest.find(">", 1)
            found.append(None if end < 0 else rest[1:end])
        else:
            found.append(rest.split(None, 1)[0] if rest else "")
        at = text.find("]:", at + 1)
    return found


def destination_problem(destination: str) -> str | None:
    """Why one raw destination is refused (None = accepted); judged on its normalised form (M-5)."""
    decoded = _BACKSLASH_ESCAPE.sub(r"\1", html.unescape(destination))
    stripped = "".join(ch for ch in decoded if not (ch.isspace() or unicodedata.category(ch).startswith("C")))
    folded = stripped.casefold()
    if folded.startswith("https://"):
        if decoded.strip() != stripped:  # embedded whitespace or a control character: browsers drop some
            return LINK_SPACE_MESSAGE
        try:
            clean_https_url("link", stripped)
        except ValueProblems as problem:
            return next(iter(problem.errors.values()))
        return None
    if folded.startswith("mailto:"):
        if decoded.strip() != stripped:
            return LINK_SPACE_MESSAGE
        return None if _MAILTO.fullmatch(stripped) else LINK_MESSAGE
    return LINK_MESSAGE


def link_problem(text: str) -> str | None:
    """The first refusal in a Markdown text (CS-14, M-5), or None."""
    if "![" in text:
        return IMAGE_MESSAGE
    if _BARE_LINK.search(text):
        return BARE_MESSAGE
    destinations = [*_scan_inline(text), *(m.group(1) for m in _AUTOLINK.finditer(text))]
    for destination in destinations:
        if destination is None:
            return MALFORMED_MESSAGE
        problem = destination_problem(destination)
        if problem is not None:
            return problem
    for destination in _reference_destinations(text):
        if destination is None:
            return MALFORMED_MESSAGE
        problem = destination_problem(destination)
        if problem == LINK_MESSAGE:
            # Ordinary prose such as "[Note]: ..." reads as a link definition; say how to write it instead.
            return REFERENCE_MESSAGE
        if problem is not None:
            return problem
    return None


# --- field parsers ---------------------------------------------------------------------------------------


def checked_markdown(path: str, raw: Any, *, max_length: int, required: bool = False) -> str:
    """Markdown source with the CS-14 link rule; `required` also refuses an empty text."""
    value = v.markdown(path, raw, max_length=max_length)
    if required and not value:
        raise ValueProblems({path: "Must not be blank."})
    problem = link_problem(value)
    if problem is not None:
        raise ValueProblems({path: problem})
    return value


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
