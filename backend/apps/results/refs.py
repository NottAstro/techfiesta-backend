"""Public references of the results module: `ER-` (a submitted result revision) and `FN-` (a finalisation),
each plus 8 Crockford base32 characters (40 random bits; the `attendance/refs.py` pattern). A collision on the
table's ref key is a database error the service turns into a retry (at most `MAX_ATTEMPTS`)."""

from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O or U
LENGTH = 8
MAX_ATTEMPTS = 3
RESULT_PREFIX = "ER-"
FINALISATION_PREFIX = "FN-"
RESULT_PATTERN = re.compile(r"^ER-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
FINALISATION_PATTERN = re.compile(r"^FN-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)


def _new(prefix: str) -> str:
    bits = secrets.randbits(5 * LENGTH)
    return prefix + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))


def new_result_ref() -> str:
    return _new(RESULT_PREFIX)


def new_finalisation_ref() -> str:
    return _new(FINALISATION_PREFIX)
