"""Idempotency keys and public references (LG-7, LG-8; FR-LDG-3, 5, 7).

A key is `<TYPE>:<source_type>:<source_id>:<participant pk>`, built only here, so that the same business event
always gives the same key (FR-LDG-7). It is unique in the database (`ledger_entry_idempotency_key`), which is
the guarantee; the engine's pre-check is an optimisation. A reference is `TX-` or `HD-` plus 8 Crockford
base32
characters (40 random bits; the `events/refs.py` precedent); the creator retries a collision up to
`MAX_ATTEMPTS` times. Neither the internal id nor the key ever reaches a participant response (I-8).
"""

from __future__ import annotations

import re
import secrets

from .errors import LedgerMisuse
from .sources import Source

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O or U
ENTRY_PREFIX = "TX-"
HOLD_PREFIX = "HD-"
LENGTH = 8
MAX_ATTEMPTS = 3
MAX_KEY_LENGTH = 200
KEY_PATTERN = re.compile(r"^[A-Z_]{3,24}:[a-z_]{1,32}:[A-Za-z0-9_-]{1,64}:[0-9]{1,19}$", re.ASCII)
# The same text as the database CHECK `ledger_entry_key_format`.
KEY_FORMAT_SQL = "idempotency_key ~ '^[A-Z_]{3,24}:[a-z_]{1,32}:[A-Za-z0-9_-]{1,64}:[0-9]{1,19}$'"


def build(entry_type: str, source: Source, participant_id: int) -> str:
    if isinstance(participant_id, bool) or not isinstance(participant_id, int) or participant_id < 1:
        raise LedgerMisuse("The participant id must be a positive integer.")
    key = f"{entry_type}:{source.type}:{source.id}:{participant_id}"
    if len(key) > MAX_KEY_LENGTH or not KEY_PATTERN.fullmatch(key):
        raise LedgerMisuse("The idempotency key is malformed.")
    return key


def new_ref(prefix: str) -> str:
    bits = secrets.randbits(5 * LENGTH)
    return prefix + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))
