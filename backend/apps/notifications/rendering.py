"""Template text: checking it and filling it in (4.7a plan §8, ET-3, ET-6, ET-7, ET-8; review M-1, L-3).

Pure functions, no database. The language is `{{ name }}` and nothing else: one pass over a placeholder
allowlist, no conditionals, loops, filters, attribute or index access, or includes. Admin text is never given
to `str.format`, `%`, `string.Template`, Django or Jinja, and a substituted value is never read again, so a
name that contains `{{ code }}` stays literal.

Two protections for credential and security emails (an Admin session is trusted, but a stolen one must not be
able to turn a genuine OTP or alarm email into a phishing message, SD-111):

* The link rule: the literal text (placeholders removed), normalised with NFKC and case-folded, may not hold
  `://`, `www.`, any `@`, a domain-like token (letters, digits and hyphens joined by dots, last label of two
  or more letters) or an IPv4-like host. It applies to the `CREDENTIAL` and `SECURITY` kinds.
* The digit rule (`CREDENTIAL` and `SECURITY`): no run of four or more digits, where up to three spaces,
  tabs, punctuation marks, dashes or underscores between digits still join them; and no digit right next to
  a placeholder that shows a number (the code, a validity, a date), so a decoy code or a phone number cannot
  be planted beside the real one (implementation review H M-1, H L-1, B L-1).

Both rules read the text after deleting invisible characters (format characters, the zero-width joiner and
non-joiner included, non-spacing marks such as the combining grapheme joiner and variation selectors, and
the Hangul fillers), which cannot otherwise split a domain or a run of digits (review H H-1, B M-1). The sent
text keeps them. A subject may not contain `=?`, which mail programs decode as an encoded word (B M-2).

Every value is cleaned before it is substituted: control and format characters (except the zero-width
non-joiner and joiner) and the line and paragraph separators become one space, so a value cannot add a header
line or a new paragraph. A stored name that holds a link-like token, any digit or `=?` is left out of the
email.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from apps.events.validation import markdown
from apps.festival.registry import ALLOWED_FORMAT_CHARACTERS, ValueProblems, clean_text

from .templates import Kind, TemplateSpec

MAX_SUBJECT_LENGTH = 200  # ET-8
MAX_BODY_LENGTH = 10_000

# L-3: `{{`, optional spaces or tabs, a lower-case name, optional spaces or tabs, `}}`. A newline or any other
# whitespace inside the braces is not a token, so it is a leftover `{{` and is refused as malformed.
TOKEN = re.compile(r"\{\{[ \t]*([a-z_][a-z0-9_]*)[ \t]*\}\}")
# A placeholder that shows a number stands as MARK (a private-use character) while the digit rule reads the
# text. Up to three characters that are neither letters, digits, MARK nor line breaks join two digits.
MARK = chr(0xE000)
SEP = r"(?:[^\w\n" + MARK + r"]|_){0,3}"
DIGIT_RUN = re.compile(r"\d(?:" + SEP + r"\d){3,}")
NEAR_NUMBER = re.compile(MARK + SEP + r"[\d" + MARK + r"]|\d" + SEP + MARK)
IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?!\d)")
HEX_HOST = re.compile(r"(?<![\w.])0x[0-9a-f]+(?:\.(?:0x[0-9a-f]+|\d+)){1,3}(?![\w.])")
DOMAIN = re.compile(r"(?<![\w.-])[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}(?!\w)")
IDEOGRAPHIC_FULL_STOP = chr(0x3002)  # NFKC leaves it alone; resolvers treat it as a dot
# Invisible characters deleted before the rules read the text: format characters (Cf, ZWJ and ZWNJ included),
# non-spacing and enclosing marks (Mn, Me: the combining grapheme joiner, variation selectors) and the Hangul
# fillers, which are letters that show as blank space.
INVISIBLE_CATEGORIES = frozenset({"Cf", "Mn", "Me"})
HANGUL_FILLERS = frozenset(chr(c) for c in (0x115F, 0x1160, 0x3164, 0xFFA0))
ENCODED_WORD = "=?"
SEPARATORS = (" ", "\t", "\n")


@dataclass(frozen=True)
class Token:
    name: str
    start: int
    end: int


def tokens(text: str) -> list[Token]:
    return [Token(m.group(1), m.start(), m.end()) for m in TOKEN.finditer(text)]


def is_malformed(text: str) -> bool:
    """A leftover `{{` or `}}` once the tokens are removed, or three braces in a row (L-3)."""
    if "{{{" in text or "}}}" in text:
        return True
    rest = TOKEN.sub("", text)
    return "{{" in rest or "}}" in rest


# --- values -------------------------------------------------------------------------------------------------


def clean_value(value: object) -> str:
    """A value as it may enter an email: each run of control characters, format characters (except ZWNJ and
    ZWJ), surrogates and line or paragraph separators becomes one space (M-1 (b))."""
    out: list[str] = []
    pending = False
    for ch in str(value):
        category = unicodedata.category(ch)
        bad = category in ("Cc", "Cf", "Cs", "Zl", "Zp") and ch not in ALLOWED_FORMAT_CHARACTERS
        if bad:
            if not pending:
                out.append(" ")
            pending = True
        else:
            out.append(ch)
            pending = False
    return "".join(out)


def fold(text: str) -> str:
    """The text as the rules read it: NFKC-normalised, case-folded, the ideographic full stop read as a dot,
    and invisible characters deleted (review H H-1, B M-1). For detection only; the sent text keeps them."""
    folded = unicodedata.normalize("NFKC", text).casefold().replace(IDEOGRAPHIC_FULL_STOP, ".")
    return "".join(
        ch
        for ch in folded
        if unicodedata.category(ch) not in INVISIBLE_CATEGORIES and ch not in HANGUL_FILLERS
    )


def link_finding(text: str) -> str | None:
    """What makes `text` link-like, in words, or None. Applied to folded text."""
    folded = fold(text)
    if "://" in folded:
        return "a link (://)"
    if "www." in folded:
        return "a web address (www.)"
    if "@" in folded:
        return "an @ sign"
    ip = IPV4.search(folded) or HEX_HOST.search(folded)
    if ip:
        return f"an IP address ({ip.group(0)})"
    domain = DOMAIN.search(folded)
    if domain:
        return f"a domain name ({domain.group(0)})"
    return None


def safe_name(name: str) -> str:
    """The stored name as an email may show it: cleaned, and empty when blank, link-like, holding any digit,
    or holding `=?` (M-1 (b), (d); implementation review). An anonymous signup chooses its own name, so a name
    must not carry a link, a phone number, a decoy code or an encoded word into a genuine email. The digit
    rule relies on this: a name never shows a digit."""
    cleaned = clean_value(name or "")
    folded = fold(cleaned)
    if (
        not folded.strip()
        or link_finding(cleaned)
        or ENCODED_WORD in folded
        or any(ch.isdigit() for ch in folded)
    ):
        return ""
    return cleaned


MAX_BLANK_LINES = 2  # 4.7b1 AN-12: blank lines kept in a row inside a multiline value


def clean_multiline(value: object) -> str:
    """A multiline value as it may enter an email body (4.7b1 AN-12): line breaks are kept as LF (CR is
    dropped, so CRLF and a lone CR are never sent), at most two blank lines in a row are kept, and every other
    control or format character, line or paragraph separator becomes a space as in `clean_value`."""
    text = str(value).replace("\r\n", "\n").replace("\r", "")
    lines = [clean_value(line) for line in text.split("\n")]
    out: list[str] = []
    blanks = 0
    for line in lines:
        if line.strip():
            blanks = 0
            out.append(line)
        else:
            blanks += 1
            if blanks <= MAX_BLANK_LINES and out:
                out.append("")
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


def substitute(text: str, value: Callable[[str], str], *, multiline: frozenset[str] = frozenset()) -> str:
    """One pass: each token is replaced by its cleaned value; replaced text is never scanned again. A name in
    `multiline` keeps its line breaks (AN-12); every other value is folded to one line."""

    def fill(match: re.Match) -> str:
        clean = clean_multiline if match.group(1) in multiline else clean_value
        return clean(value(match.group(1)))

    return TOKEN.sub(fill, text)


def sample_render(spec: TemplateSpec, subject: str, body: str) -> tuple[str, str]:
    """The preview: fixed sample values, no provider, no mint (M-2)."""
    samples = spec.sample_values()
    multiline = frozenset(p.name for p in spec.placeholders if p.multiline)
    return substitute(subject, samples.__getitem__), substitute(
        body, samples.__getitem__, multiline=multiline
    )


# --- checking -----------------------------------------------------------------------------------------------


def normalise(raw_subject, raw_body) -> tuple[str, str, dict[str, str]]:
    """The subject and body as stored (trimmed, line breaks as newlines), and any character-level refusal."""
    errors: dict[str, str] = {}
    subject = body = ""
    if isinstance(raw_subject, str) and ("\n" in raw_subject.strip() or "\r" in raw_subject.strip()):
        errors["subject"] = "Must be a single line."
    else:
        try:
            subject = clean_text("subject", raw_subject, max_length=MAX_SUBJECT_LENGTH)
        except ValueProblems as problem:
            errors.update(problem.errors)
    try:
        body = markdown("body", raw_body, max_length=MAX_BODY_LENGTH)
        if not body:
            errors["body"] = "Must not be blank."
    except ValueProblems as problem:
        errors.update(problem.errors)
    return subject, body, errors


def _literal(text: str, filler: str) -> str:
    return TOKEN.sub(filler, text)


def _field_problem(spec: TemplateSpec, text: str, *, in_subject: bool) -> str | None:
    """The first refusal for one field's text, by the rules of the template's kind."""
    if is_malformed(text):
        return (
            "Contains a malformed placeholder. Write {{ name }}: two braces each side, and no other braces."
        )
    found = tokens(text)
    allowed = spec.subject_names if in_subject else spec.names
    unknown = sorted({t.name for t in found if t.name not in spec.names})
    if unknown:
        return f"Unknown placeholder: {', '.join(unknown)}. Allowed: {', '.join(allowed)}."
    if in_subject:
        multiline_refused = sorted(
            {t.name for t in found if (p := spec.placeholder(t.name)) is not None and p.multiline}
        )
        if multiline_refused:  # 4.7b1 AN-12: a subject is one line
            return f"Not allowed in the subject: {', '.join(multiline_refused)} (it has several lines)."
        refused = sorted({t.name for t in found if t.name not in spec.subject_names})
        if refused:
            return f"Not allowed in the subject: {', '.join(refused)}. Allowed: {', '.join(allowed)}."
    if in_subject and ENCODED_WORD in fold(_literal(text, "")):
        return "Must not contain =? (mail programs decode it as an encoded word, showing other text)."
    if spec.kind in (Kind.CREDENTIAL, Kind.SECURITY):
        # Placeholders removed two ways: joined (so `foo{{ x }}.in` is read as `foo.in`) and as a letter
        # (so `x.{{ name }}` and `{{ name }}.in` read as domains): a value can complete a domain either way.
        for filler in ("", "xx"):
            link = link_finding(_literal(text, filler))
            if link:
                return f"Must not contain {link}."
        return _digit_problem(spec, text)
    return None


def _digit_problem(spec: TemplateSpec, text: str) -> str | None:
    """The digit rule (review H M-1, H L-1, B L-1). A placeholder that shows a number reads as MARK; any other
    placeholder reads both as nothing (a name can be empty) and as a letter."""
    for other in ("", "x"):

        def fill(match: re.Match, other: str = other) -> str:
            placeholder = spec.placeholder(match.group(1))
            return MARK if placeholder is not None and placeholder.numeric else other

        filled = fold(TOKEN.sub(fill, text))
        if DIGIT_RUN.search(filled):
            return "Must not contain a run of four or more digits."
        if NEAR_NUMBER.search(filled):
            return (
                "Must not put digits right next to a placeholder that shows a number, such as {{ code }}: "
                "they would read as one number."
            )
    return None


def _body_placeholder_problem(spec: TemplateSpec, body: str) -> str | None:
    found = tokens(body)
    present = {t.name for t in found}
    missing = [name for name in spec.required_names if name not in present]
    if missing:
        return "Must contain " + ", ".join("{{ " + name + " }}" for name in missing) + "."
    if spec.kind != Kind.CREDENTIAL:
        return None
    for name in spec.credential_names:  # ET-7 (a), (b)
        mine = [t for t in found if t.name == name]
        label = "{{ " + name + " }}"
        if len(mine) != 1:
            return f"{label} must appear exactly once."
        token = mine[0]
        if spec.placeholder(name).alone_on_line:
            line_start = body.rfind("\n", 0, token.start) + 1
            line_end = body.find("\n", token.end)
            line = body[line_start : len(body) if line_end == -1 else line_end]
            if line.strip(" \t") != body[token.start : token.end]:
                return f"{label} must be alone on its line."
        else:
            before = body[token.start - 1] if token.start else "\n"
            after = body[token.end] if token.end < len(body) else "\n"
            if before not in SEPARATORS or after not in SEPARATORS:
                return f"{label} must have a space or a line break on both sides."
    return None


def validate(spec: TemplateSpec, subject: str, body: str) -> dict[str, str]:
    """Every refusal for this text, by field (`subject`, `body`); empty when it may be saved or sent.

    The text is checked as given after `normalise` (stored text already went through it). Nothing here reads a
    value or touches the database."""
    subject, body, errors = normalise(subject, body)
    if "subject" not in errors:
        problem = _field_problem(spec, subject, in_subject=True)
        if problem:
            errors["subject"] = problem
    if "body" not in errors:
        problem = _field_problem(spec, body, in_subject=False) or _body_placeholder_problem(spec, body)
        if problem:
            errors["body"] = problem
    if not errors:
        for check in spec.extra_checks:  # ET-17
            for name, message in check(spec, subject, body).items():
                errors.setdefault(name, message)
    return errors
