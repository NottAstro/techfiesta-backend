"""Public references (CK-4): `OR-` (an order) and `RG-` (a registration) plus 8 Crockford base32
characters (40 random bits; the `events/refs.py` pattern). A collision on `..._ref_key` is retried by the
creator, at most `MAX_ATTEMPTS` times. No internal id leaves the API (I-8)."""

from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O or U
ORDER_PREFIX = "OR-"
REGISTRATION_PREFIX = "RG-"
TEAM_PREFIX = "TM-"
MEMBERSHIP_PREFIX = "IV-"
REVIEW_FLAG_PREFIX = "RF-"
LENGTH = 8
MAX_ATTEMPTS = 3
BODY = "[0-9A-HJKMNP-TV-Z]{8}"
ORDER_PATTERN = re.compile(rf"^OR-{BODY}$", re.ASCII)
REGISTRATION_PATTERN = re.compile(rf"^RG-{BODY}$", re.ASCII)
TEAM_PATTERN = re.compile(rf"^TM-{BODY}$", re.ASCII)
MEMBERSHIP_PATTERN = re.compile(rf"^IV-{BODY}$", re.ASCII)
REVIEW_FLAG_PATTERN = re.compile(rf"^RF-{BODY}$", re.ASCII)


def _new(prefix: str) -> str:
    bits = secrets.randbits(5 * LENGTH)
    return prefix + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))


def new_order_ref() -> str:
    return _new(ORDER_PREFIX)


def new_registration_ref() -> str:
    return _new(REGISTRATION_PREFIX)


def new_team_ref() -> str:
    """4.6c1 TM-4: a team (`TM-`)."""
    return _new(TEAM_PREFIX)


def new_membership_ref() -> str:
    """4.6c1 TM-4: a team slot or invitation (`IV-`); it is the `memberId` of the roster routes."""
    return _new(MEMBERSHIP_PREFIX)


def new_review_flag_ref() -> str:
    """4.6c2 (FR-TEAM-51): an Admin eligibility-review flag (`RF-`)."""
    return _new(REVIEW_FLAG_PREFIX)
