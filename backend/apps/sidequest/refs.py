"""Public references: a two-letter prefix and 8 Crockford base32 characters (40 random bits), as the other
apps do. `LS-` lab session, `AT-` attempt, `LC-` lab check-in, `RF-` result file, `PF-` proctor flag, `RD-`
reversal due."""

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
PROCTOR_FLAG = "PF-"
REVERSAL_DUE = "RD-"
LEADERBOARD = "LB-"
DAY_SETTLEMENT = "DS-"
MYSTERY_CONFIG = "MQ-"
_PATTERN = "[0-9A-HJKMNP-TV-Z]{8}"
SESSION_PATTERN = re.compile(rf"^LS-{_PATTERN}\Z")
ATTEMPT_PATTERN = re.compile(rf"^AT-{_PATTERN}\Z")
CHECKIN_PATTERN = re.compile(rf"^LC-{_PATTERN}\Z")
RESULT_FILE_PATTERN = re.compile(rf"^RF-{_PATTERN}\Z")
FLAG_PATTERN = re.compile(rf"^PF-{_PATTERN}\Z")
REVERSAL_DUE_PATTERN = re.compile(rf"^RD-{_PATTERN}\Z")
LEADERBOARD_PATTERN = re.compile(rf"^LB-{_PATTERN}\Z")
DAY_SETTLEMENT_PATTERN = re.compile(rf"^DS-{_PATTERN}\Z")
MYSTERY_CONFIG_PATTERN = re.compile(rf"^MQ-{_PATTERN}\Z")


def new_ref(prefix: str) -> str:
    bits = secrets.randbits(5 * LENGTH)
    return prefix + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))
