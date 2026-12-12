# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The public run reference (RC-2): `RR-` plus 8 Crockford base32 characters (40 random bits)."""

from __future__ import annotations

import secrets

from .types import REF_PATTERN, REF_PREFIX

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
LENGTH = 8
MAX_ATTEMPTS = 3


def new_ref() -> str:
    bits = secrets.randbits(5 * LENGTH)
    return REF_PREFIX + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))


def valid_ref(value: object) -> bool:
    return isinstance(value, str) and REF_PATTERN.match(value) is not None
