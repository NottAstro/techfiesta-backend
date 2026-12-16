"""Public references: a prefix and eight characters of the Crockford alphabet, never a row id."""

from __future__ import annotations

import re
import secrets

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_PATTERN = "[0-9A-HJKMNP-TV-Z]{8}"
POOL_PATTERN = re.compile(rf"^CP-{_PATTERN}\Z")
DEFINITION_PATTERN = re.compile(rf"^CD-{_PATTERN}\Z")
ASSIGNMENT_PATTERN = re.compile(rf"^CA-{_PATTERN}\Z")


def draw(prefix: str) -> str:
    return f"{prefix}-{''.join(secrets.choice(_ALPHABET) for _ in range(8))}"
