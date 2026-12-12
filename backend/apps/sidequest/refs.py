"""Public references: a two-letter prefix and 8 Crockford base32 characters (40 random bits), as the other
apps do. `LS-` lab session, `AT-` attempt, `LC-` lab check-in, `RF-` result file."""

from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # no I, L, O or U
LENGTH = 8
MAX_ATTEMPTS = 3
SESSION = "LS-"
ATTEMPT = "AT-"
CHECKIN = "LC-"
RESULT_FILE = "RF-"
_PATTERN = "[0-9A-HJKMNP-TV-Z]{8}"
SESSION_PATTERN = re.compile(rf"^LS-{_PATTERN}\Z")
ATTEMPT_PATTERN = re.compile(rf"^AT-{_PATTERN}\Z")
CHECKIN_PATTERN = re.compile(rf"^LC-{_PATTERN}\Z")
RESULT_FILE_PATTERN = re.compile(rf"^RF-{_PATTERN}\Z")


def new_ref(prefix: str) -> str:
    bits = secrets.randbits(5 * LENGTH)
    return prefix + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))
