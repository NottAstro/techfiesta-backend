"""The Markdown link rule (4.2a CS-14, M-5, TD-35; moved here by 4.2b EF-15, M-1).

The scan moved verbatim from `apps.content.validation` (which re-exports every name, so 4.2a's behaviour and
tests are unchanged) because `content.validation` imports `events.validation`: `events` cannot import
`content` without inverting the dependency. It now guards four Markdown fields that reach the public site:
the FAQ answer and speaker biography (4.2a), and the event and exhibit descriptions (4.2b, SD-113).

The scan is defence in depth beyond Team A's rendering with raw HTML disabled: every destination, in an
inline link, an angle-bracket destination, an autolink or a reference definition anywhere (block quotes and
list items included), is normalised first (HTML entities decoded, backslash escapes removed, ASCII whitespace
and control characters stripped, case folded) and must then be `https://` (TD-35) or `mailto:` with an
address. Markdown images (`![`) are refused. Raw HTML is not scanned: it is disabled at rendering.

The scan is bounded (4.2b L-6): a text with more than `MAX_LINK_CANDIDATES` link candidates is refused
before any destination is read, so a text such as `"](" * 5000` cannot make the work grow with the square of
the text. The cap applies to every field this scan guards, so it is a deliberate change to 4.2a: a FAQ answer
or a speaker biography with more than 200 link candidates is now refused too (recorded in TD-51)."""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Any

from apps.festival.registry import ValueProblems, clean_https_url

from . import validation as v

LINK_MESSAGE = "Links must start with https:// or mailto: (a web address or an email address)."
REFERENCE_MESSAGE = (
    'Text such as "[Note]: ..." is read as a link definition, so an https:// or mailto: link must follow '
    'the colon. Write "Note: ..." instead.'
)
IMAGE_MESSAGE = "Images are not accepted in this text."
LINK_SPACE_MESSAGE = "A link must not contain spaces or control characters."
BARE_MESSAGE = "Write web addresses starting with https://."
MALFORMED_MESSAGE = "A link destination is not closed or its parentheses do not balance."
TOO_MANY_LINKS_MESSAGE = "Too many links to check; split the text."
MAX_LINK_CANDIDATES = 200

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
    autolinks = [m.group(1) for m in _AUTOLINK.finditer(text)]
    # L-6: counted before any destination is read, so the scan below is bounded by the cap.
    if text.count("](") + text.count("]:") + len(autolinks) > MAX_LINK_CANDIDATES:
        return TOO_MANY_LINKS_MESSAGE
    destinations = [*_scan_inline(text), *autolinks]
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


def checked_markdown(path: str, raw: Any, *, max_length: int, required: bool = False) -> str:
    """Markdown source with the CS-14 link rule; `required` also refuses an empty text."""
    value = v.markdown(path, raw, max_length=max_length)
    if required and not value:
        raise ValueProblems({path: "Must not be blank."})
    problem = link_problem(value)
    if problem is not None:
        raise ValueProblems({path: problem})
    return value
