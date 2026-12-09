"""The immutable public event reference (E-5): `EV-` plus 8 Crockford base32 characters (40 random bits).

Used as `AuditLog.event_ref` and recommended as the public `id` in 4.2b. The slug can change (FR-API-19), the
internal id must never leave the API (I-8); the reference is neither. A collision on `events_event_ref_key` is
retried by the creator (at most 3 attempts)."""

from __future__ import annotations

import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O or U
PREFIX = "EV-"
LENGTH = 8
MAX_ATTEMPTS = 3


def new_ref() -> str:
    bits = secrets.randbits(5 * LENGTH)
    return PREFIX + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))
