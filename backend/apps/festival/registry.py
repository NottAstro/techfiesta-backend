"""The typed settings registry (4.1 plan S-1, S-2, 5.6).

One entry per editable setting: its kind, how a raw JSON value is parsed and validated (strictly; nothing is
coerced), and how the parsed value is written into a JSON-native snapshot (dates as ISO strings, S-2).

`SETTING_FIELDS` (the 19 integer settings) and `FESTIVAL_SETTING_FIELDS` stay defined in `models.py` and are
imported here; the registry never redefines them (S-1, the portal's drift test reads `models.py`). The integer
settings keep their bounds and cross-checks in `service.py` (TD-14, NFR-SEC-3): their `FieldSpec` has no
`parse`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import timezone

from .models import (
    CHALLENGE_SETTING_FIELDS,
    COIN_SETTING_FIELDS,
    FESTIVAL_SETTING_FIELDS,
    MAX_ADJUSTMENT_THRESHOLD,
    MAX_FESTIVAL_DAYS,
    MAX_RETENTION_DAYS,
    MAX_STOCK_GUARD_MARGIN,
    MAX_TOPUP_PAISE,
    MAX_TOPUP_RATE,
    MIN_TOPUP_PAISE,
    MIN_TOPUP_RATE,
    PRIVACY_SETTING_FIELDS,
    RETENTION_FLOOR_DAYS,
    SETTING_FIELDS,
    SIDEQUEST_SETTING_FIELDS,
    TOPUP_PAISE_STEP,
    LeaderboardNameDisplay,
)

DAY_LABELS = "day_labels"  # a pseudo-setting: one label per derived day (FestivalDay rows)
EDITABLE: tuple[str, ...] = (
    *SETTING_FIELDS,
    *FESTIVAL_SETTING_FIELDS,
    *COIN_SETTING_FIELDS,
    *SIDEQUEST_SETTING_FIELDS,
    *PRIVACY_SETTING_FIELDS,
    *CHALLENGE_SETTING_FIELDS,
    DAY_LABELS,
)

MAX_SOCIAL_LINKS = 12
MAX_LABEL_LENGTH = 40  # day labels and social-link labels
MAX_URL_LENGTH = 500
MAX_EMAIL_LENGTH = 254
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# RFC 3986 unreserved, reserved and "%" characters, without the apostrophe (see clean_https_url).
URL_CHARACTERS = re.compile(r"[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+")
BAD_PERCENT_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
# A DNS hostname as urlsplit returns it (lower case): dot-separated labels of letters, digits and inner
# hyphens.
HOSTNAME = re.compile(
    r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"
)
TEXT_LIMITS = {
    "festival_name": 100,
    "former_name": 100,
    "city": 100,
    "edition": 40,
    "theme": 200,
    "tagline": 200,
    "host": 200,
}
NAME_MAX_LENGTH = 100  # campus and category names


class ValueProblems(Exception):
    """A raw value is refused; `errors` maps a payload path (e.g. `social_links[1].url`) to a message."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("invalid value")
        self.errors = errors


@dataclass(frozen=True)
class FieldSpec:
    kind: str  # "integer" | "date" | "datetime" | "boolean" | "text" | "email" | "links" | "labels"
    parse: Callable[[str, Any], Any] | None  # (field name, raw) -> parsed; raises ValueProblems
    to_json: Callable[[Any], Any] = lambda value: value  # noqa: E731


# Zero-width non-joiner and joiner (category Cf) are needed to shape Indic scripts and to build emoji
# sequences, so they are the only "other" characters allowed (4.1 review H L-3). Every other category C
# character stays refused, bidi overrides and zero-width spaces included; so are line and paragraph
# separators (Zl, Zp), since every one of these fields is a single line (4.1 security review, info).
ALLOWED_FORMAT_CHARACTERS = frozenset({"\u200c", "\u200d"})  # ZWNJ, ZWJ


def has_control_characters(text: str) -> bool:
    for ch in text:
        category = unicodedata.category(ch)
        if category in ("Zl", "Zp") or (category.startswith("C") and ch not in ALLOWED_FORMAT_CHARACTERS):
            return True
    return False


def clean_text(path: str, raw: Any, *, max_length: int) -> str:
    """A trimmed, non-empty string of at most `max_length` characters with no control characters."""
    if not isinstance(raw, str):
        raise ValueProblems({path: "Must be text."})
    value = raw.strip()
    if not value:
        raise ValueProblems({path: "Must not be blank."})
    if len(value) > max_length:
        raise ValueProblems({path: f"Must be at most {max_length} characters."})
    if any(unicodedata.category(ch) == "Cn" for ch in value):
        # Unassigned in this server's Unicode version (Python 3.12: Unicode 15.0), e.g. a newer emoji:
        # refused, with a message that says so rather than "control characters" (4.1 re-review N-5).
        raise ValueProblems({path: "Contains a character this server does not recognise yet."})
    if has_control_characters(value):
        raise ValueProblems({path: "Must not contain control characters."})
    return value


def _parse_date(name: str, raw: Any) -> date | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not DATE_PATTERN.match(raw):
        raise ValueProblems({name: "Must be a date as YYYY-MM-DD, or null."})
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueProblems({name: "Not a real calendar date."}) from None


def _parse_bool(name: str, raw: Any) -> bool:
    if not isinstance(raw, bool):
        raise ValueProblems({name: "Must be true or false."})
    return raw


def _optional_text(name: str, raw: Any) -> str | None:
    return None if raw is None else clean_text(name, raw, max_length=TEXT_LIMITS[name])


def _parse_email(name: str, raw: Any) -> str | None:
    if raw is None:
        return None
    value = clean_text(name, raw, max_length=MAX_EMAIL_LENGTH)
    try:
        validate_email(value)
    except ValidationError:
        raise ValueProblems({name: "Enter a valid email address."}) from None
    return value.lower()


def _parse_social_links(name: str, raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        raise ValueProblems({name: "Must be a list."})
    if len(raw) > MAX_SOCIAL_LINKS:
        raise ValueProblems({name: f"At most {MAX_SOCIAL_LINKS} links."})
    errors: dict[str, str] = {}
    links: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        where = f"{name}[{index}]"
        if not isinstance(entry, dict) or set(entry) != {"label", "url"}:
            errors[where] = "Must be an object with exactly label and url."
            continue
        label = url = None
        try:
            label = clean_text(f"{where}.label", entry["label"], max_length=MAX_LABEL_LENGTH)
        except ValueProblems as problem:
            errors.update(problem.errors)
        try:
            url = clean_https_url(f"{where}.url", entry["url"])
        except ValueProblems as problem:
            errors.update(problem.errors)
        if url is not None:
            # Scheme and host ignore case; the path, query and fragment do not (4.1 review H L-4).
            parts = urlsplit(url)
            key = urlunsplit(
                (parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, parts.fragment)
            )
            if key in seen:
                errors[f"{where}.url"] = "Duplicate link."
            seen.add(key)
        if label is not None and url is not None:
            links.append({"label": label, "url": url})
    if errors:
        raise ValueProblems(errors)
    return links


def clean_https_url(path: str, raw: Any) -> str:
    """An absolute https URL that Team A can place in an HTML attribute (4.1 security review L-1).

    Only RFC 3986 characters are accepted, without the apostrophe: no backslash (browsers read it as a slash,
    so the host a reviewer sees would differ from the one a browser opens), no quotes, angle brackets,
    backtick, braces, pipe or caret, and nothing outside ASCII (an internationalised host is entered in its
    xn-- form).
    Every % starts a valid escape, the port is in range, and the host is a hostname. `@` is allowed in the
    path (`https://www.youtube.com/@channel`) but never in the authority (no credentials).
    """
    value = clean_text(path, raw, max_length=MAX_URL_LENGTH)
    if re.search(r"\s", value):
        raise ValueProblems({path: "Must not contain spaces."})
    if not URL_CHARACTERS.fullmatch(value) or BAD_PERCENT_ESCAPE.search(value):
        raise ValueProblems(
            {path: "Use only the characters allowed in a web address (no quotes, < > \\ or spaces)."}
        )
    try:
        parts = urlsplit(value)
        host = parts.hostname
        port = parts.port  # raises ValueError when out of range
    except ValueError:
        raise ValueProblems({path: "Not a valid URL."}) from None
    if parts.scheme != "https" or not host or "@" in parts.netloc:
        raise ValueProblems({path: "Must be an absolute https:// URL with no credentials."})
    if not HOSTNAME.fullmatch(host) or port == 0:
        raise ValueProblems({path: "Not a valid web address host."})
    # 4.2a review M-3: the scheme and host ignore case, so the stored form is lower-cased there (the path,
    # query and fragment keep theirs, byte for byte). A mixed-case scheme would otherwise pass here and then
    # fail a database `LIKE 'https://%'` CHECK with a 500. `value` starts with the scheme, "://" and the
    # authority.
    prefix = len("https://") + len(parts.netloc)
    return "https://" + parts.netloc.lower() + value[prefix:]


def _parse_day_labels(name: str, raw: Any) -> list[str | None]:
    """Shape and content only. The length must equal the resulting day count, which the service knows."""
    if not isinstance(raw, list):
        raise ValueProblems({name: "Must be a list with one entry per day."})
    if len(raw) > MAX_FESTIVAL_DAYS:  # no festival has more days; refuse before walking the list
        raise ValueProblems({name: f"At most {MAX_FESTIVAL_DAYS} entries."})
    errors: dict[str, str] = {}
    labels: list[str | None] = []
    for index, entry in enumerate(raw):
        try:
            labels.append(None if entry is None else clean_text(f"{name}[{index}]", entry, max_length=40))
        except ValueProblems as problem:
            errors.update(problem.errors)
    if errors:
        raise ValueProblems(errors)
    return labels


def _date_json(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


# 4.4a LG-13 (FR-TOP-19b, 20; plan section 10): an ISO 8601 instant with an offset, from 2000-01-01 up to (not
# including) 2100-01-01, or null (no coin expiry). A naive time is refused: an expiry without an offset would
# mean a different instant on every server.
COIN_EXPIRY_MIN = datetime(2000, 1, 1, tzinfo=UTC)
COIN_EXPIRY_MAX = datetime(2100, 1, 1, tzinfo=UTC)
COIN_EXPIRY_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})\Z", re.ASCII
)


def _parse_coin_expiry(name: str, raw: Any) -> datetime | None:
    if raw is None:
        return None
    message = "Must be an ISO 8601 date and time with an offset (e.g. 2027-02-21T22:00:00+05:30), or null."
    if not isinstance(raw, str) or not COIN_EXPIRY_PATTERN.match(raw):  # NUL and control characters fail here
        raise ValueProblems({name: message})
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise ValueProblems({name: message}) from None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueProblems({name: message})
    if not COIN_EXPIRY_MIN <= value < COIN_EXPIRY_MAX:
        raise ValueProblems({name: "Must be from 2000-01-01 up to (not including) 2100-01-01."})
    return value


def _coin_expiry_json(value: datetime | None) -> str | None:
    """The instant in the platform's time zone (its offset shown, FR-TOP-21), so the same instant always gives
    the same text and an unchanged value is not reported as a change."""
    return None if value is None else timezone.localtime(value).isoformat()


def _parse_adjustment_threshold(name: str, raw: Any) -> int | None:
    """4.4b AJ-15 (SD-114 (3)): whole coins from 0 to 10^9, or null (unset: every Coin Manager adjustment
    waits for an Admin). A JSON integer only: a boolean, a float and a string are refused, not coerced."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueProblems({name: "Must be a whole number of coins, or null."})
    if not 0 <= raw <= MAX_ADJUSTMENT_THRESHOLD:
        raise ValueProblems({name: f"Must be from 0 to {MAX_ADJUSTMENT_THRESHOLD}, or null."})
    return raw


def _parse_topup_rate(name: str, raw: Any) -> int | None:
    """4.11a TU-4, B-1 (FR-TOP-1, 2): whole coins per rupee from 1 to 10,000, or null (unset: top-ups are
    refused, FR-TOP-3). A JSON integer only: a boolean, a float and a string are refused, not coerced."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueProblems({name: "Must be a whole number of coins per rupee, or null."})
    if not MIN_TOPUP_RATE <= raw <= MAX_TOPUP_RATE:
        raise ValueProblems({name: f"Must be from {MIN_TOPUP_RATE} to {MAX_TOPUP_RATE}, or null."})
    return raw


def _parse_topup_amount(name: str, raw: Any) -> int | None:
    """4.11a TU-5, TU-6 (FR-TOP-6, B-05): paise, a multiple of 100 (whole rupees) from 100 to 10^9, or null
    (no limit). A JSON integer only."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueProblems({name: "Must be a whole number of paise, or null."})
    if not MIN_TOPUP_PAISE <= raw <= MAX_TOPUP_PAISE:
        raise ValueProblems({name: f"Must be from {MIN_TOPUP_PAISE} to {MAX_TOPUP_PAISE} paise, or null."})
    if raw % TOPUP_PAISE_STEP:
        raise ValueProblems({name: "Must be a whole number of rupees (a multiple of 100 paise), or null."})
    return raw


def _parse_stock_guard_margin(name: str, raw: Any) -> int | None:
    """4.11b2 (FR-TOP-6b): whole coins from 0 to 10^9, or null (the guard is off). A JSON integer only."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueProblems({name: "Must be a whole number of coins, or null."})
    if not 0 <= raw <= MAX_STOCK_GUARD_MARGIN:
        raise ValueProblems({name: f"Must be from 0 to {MAX_STOCK_GUARD_MARGIN}, or null."})
    return raw


def _parse_leaderboard_name_display(name: str, raw: Any) -> str:
    """4.8d LB-C1: NONE or FIRST_NAME_INITIAL."""
    if not isinstance(raw, str) or raw not in LeaderboardNameDisplay.values:
        raise ValueProblems({name: f"Must be one of: {', '.join(LeaderboardNameDisplay.values)}."})
    return raw


def _parse_retention_days(name: str, raw: Any) -> int | None:
    """4.15b PG-5: whole days within the typing-error bound, or null (unset: every purge action refuses)."""
    if raw is None:
        return None
    if type(raw) is not int or not RETENTION_FLOOR_DAYS <= raw <= MAX_RETENTION_DAYS:
        raise ValueProblems(
            {name: f"Must be from {RETENTION_FLOOR_DAYS} to {MAX_RETENTION_DAYS} days, or null."}
        )
    return raw


SPECS: dict[str, FieldSpec] = {
    **{name: FieldSpec("integer", None) for name in SETTING_FIELDS},
    "festival_start_date": FieldSpec("date", _parse_date, _date_json),
    "festival_end_date": FieldSpec("date", _parse_date, _date_json),
    "provisional_timings": FieldSpec("boolean", _parse_bool),
    **{name: FieldSpec("text", _optional_text) for name in TEXT_LIMITS},
    "contact_email": FieldSpec("email", _parse_email),
    "social_links": FieldSpec("links", _parse_social_links),
    "coin_expiry_at": FieldSpec("datetime", _parse_coin_expiry, _coin_expiry_json),
    "manual_adjustment_approval_threshold": FieldSpec("integer", _parse_adjustment_threshold),
    "personal_data_retention_days": FieldSpec("integer", _parse_retention_days),
    "topup_coins_per_rupee": FieldSpec("integer", _parse_topup_rate),
    "topup_min_amount_paise": FieldSpec("integer", _parse_topup_amount),
    "topup_max_total_paise": FieldSpec("integer", _parse_topup_amount),
    "topup_closed": FieldSpec("boolean", _parse_bool),
    "topup_stock_guard_margin_coins": FieldSpec("integer", _parse_stock_guard_margin),
    "leaderboard_name_display": FieldSpec("enum", _parse_leaderboard_name_display),
    "challenges_live_since": FieldSpec("datetime", _parse_coin_expiry, _coin_expiry_json),
    DAY_LABELS: FieldSpec("labels", _parse_day_labels),
}
assert set(SPECS) == set(EDITABLE)  # noqa: S101  (a registry gap is a programming error, caught at import)


def to_json(name: str, value: Any) -> Any:
    """The JSON-native form of a parsed value (S-2): dates become ISO strings."""
    return SPECS[name].to_json(value)
