"""Application references (AC-6): `AC-` plus 8 Crockford base32 characters (40 random bits)."""

from __future__ import annotations

import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # no I, L, O or U
LENGTH = 8
MAX_ATTEMPTS = 3


def new_ref() -> str:
    bits = secrets.randbits(5 * LENGTH)
    return "AC-" + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))
