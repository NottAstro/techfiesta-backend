"""The public top-up reference (TU-21): `TU-` plus 8 Crockford base32 characters (40 random bits).

It is also the ledger source id, so it is drawn before the `TOPUP_PENDING` note is posted. The internal id
never leaves the API (I-8). The creator redraws, at most `MAX_REF_ATTEMPTS` times, when the ledger replays an
older entry, refuses the key, or `topups_ref_key` collides (4.12a M-1).
"""

from __future__ import annotations

import secrets

from .constants import REF_PATTERN, REF_PREFIX

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
LENGTH = 8


def new_ref() -> str:
    bits = secrets.randbits(5 * LENGTH)
    return REF_PREFIX + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))


def valid_ref(value: object) -> bool:
    return isinstance(value, str) and REF_PATTERN.match(value) is not None
