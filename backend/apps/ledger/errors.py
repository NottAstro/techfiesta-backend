"""What the ledger engine raises (4.4a plan section 5.1; SD-114 (4)).

* `LedgerRefusal` is a business refusal of one posting: the caller maps its `reason` to its own API error
  (`INSUFFICIENT_COINS`, `COIN_SPENDING_CLOSED`, `ACCOUNT_NOT_ACTIVE` are the SRS section 15.5 codes of the
  same
  names; the others are the caller's to word). It is deliberately NOT an `ApiError`: the engine has no HTTP
  vocabulary, and a batch can catch one account's refusal without failing as a whole.
* `LedgerMisuse` is a programming error (no lock, a second `lock()`, an unknown source type, a bad key, an
  unregistered type, a posting outside a transaction). It is a 500 and is never mapped.
* `IdempotencyMismatch` is a replay of a key with different content (FR-LDG-5): a 500, logged by key.
"""

from __future__ import annotations

from enum import StrEnum


class Refusal(StrEnum):
    ACCOUNT_NOT_ACTIVE = "ACCOUNT_NOT_ACTIVE"  # SRS 15.5; the participant's own earning, and every spend
    COIN_SPENDING_CLOSED = "COIN_SPENDING_CLOSED"  # SRS 15.5; FR-TOP-19c
    INSUFFICIENT_COINS = "INSUFFICIENT_COINS"  # SRS 15.5; FR-LDG-10, 11
    HOLD_NOT_ACTIVE = "HOLD_NOT_ACTIVE"  # a hold that was already settled or released
    HOLD_EXPIRED = "HOLD_EXPIRED"  # M-4: a settlement after expires_at
    NOT_REVERSIBLE = "NOT_REVERSIBLE"  # no such entry, or one that cannot be reversed
    ALREADY_REVERSED = "ALREADY_REVERSED"
    INVALID_REASON = "INVALID_REASON"
    UNKNOWN_HOLD = "UNKNOWN_HOLD"


class LedgerRefusal(Exception):
    def __init__(self, reason: Refusal, *, field: str = "", message: str = "") -> None:
        super().__init__(message or reason.value)
        self.reason = reason
        self.code = reason.value
        self.field = field
        self.message = message or reason.value


class LedgerMisuse(Exception):
    """A programming error in a caller of the engine."""


class IdempotencyMismatch(Exception):
    """An existing entry has the replayed key but different content."""

    def __init__(self, key: str) -> None:
        super().__init__(f"The idempotency key {key} exists with different content.")
        self.key = key
