"""The public payment reference (PY-15): `PY-` plus 8 Crockford base32 characters (40 random bits).

It is the payment's public id and the receipt sent to the gateway (`create_order(receipt=...)`). The internal
id never leaves the API (I-8). A collision on `pay_ref_key` is retried by the creator, at most 3 attempts.
"""

from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O or U
PREFIX = "PY-"
LENGTH = 8
MAX_ATTEMPTS = 3
PATTERN = re.compile(r"^PY-[0-9A-HJKMNP-TV-Z]{8}\Z")


def new_ref() -> str:
    bits = secrets.randbits(5 * LENGTH)
    return PREFIX + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))


def valid_ref(value: object) -> bool:
    return isinstance(value, str) and PATTERN.match(value) is not None
