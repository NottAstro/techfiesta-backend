"""The six-character redemption code (RD-7; FR-RDM-12b): Crockford base 32 from `secrets`, never reusable
(`redemption_code_key` is unique over every redemption)."""

from __future__ import annotations

import secrets
import unicodedata

from .constants import CODE_PATTERN, CROCKFORD

_FOLD = str.maketrans({"O": "0", "I": "1", "L": "1"})


def draw_code() -> str:
    return "".join(secrets.choice(CROCKFORD) for _ in range(6))


def normalise_code(raw: object) -> str | None:
    """The code as stored, or None when the input cannot be one (RD-7: trimmed, upper case, O to 0, I and L to
    1). A non-string, a control character or a wrong length never reaches a query."""
    if not isinstance(raw, str) or len(raw) > 64:
        return None
    value = raw.strip().upper().translate(_FOLD)
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        return None
    return value if CODE_PATTERN.fullmatch(value) else None
