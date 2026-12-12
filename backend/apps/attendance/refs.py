"""The public reference of an attendance record: `CI-` plus 8 Crockford base32 characters (40 random bits; the
`registrations/refs.py` pattern). A collision on `attendance_record_ref_key` is a database error the service
turns into a retry (at most `MAX_ATTEMPTS`)."""

from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O or U
PREFIX = "CI-"
LENGTH = 8
MAX_ATTEMPTS = 3
PATTERN = re.compile(r"^CI-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)


def new_ref() -> str:
    bits = secrets.randbits(5 * LENGTH)
    return PREFIX + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))
