"""The top-up terms (TU-8, B-5; FR-TOP-22, 23, AT-TOP-18): code-owned and versioned.

There are four statements. The expiry statement is rendered from the coin expiry the participant is shown;
the record stores `terms_version` and `disclosed_expiry_at`, so the exact text that was acknowledged can be
regenerated. They are not Admin-editable: an editable text could drop a required statement, which no
validator can detect. A change of wording is a new version here, never an edit of an old one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

from .constants import TERMS_VERSION

REFUND = "Top-ups are non-refundable."
CONVERSION = "Coins cannot be converted back into money."
AVAILABILITY = "Redemption is subject to availability: items may run out of stock."
NO_EXPIRY_SET = "No expiry has been set yet. The organisers may set one, and coins have no value after it."


@dataclass(frozen=True)
class Terms:
    version: int
    statements: tuple[str, str, str, str]  # expiry, refund, conversion, availability

    def as_payload(self) -> dict:
        return {"version": self.version, "statements": list(self.statements)}


def local_text(moment: datetime) -> str:
    """The date as 4.7a renders it in an email (Asia/Kolkata): `01 Feb 2027, 23:59 IST`."""
    return timezone.localtime(moment).strftime("%d %b %Y, %H:%M %Z")


def expiry_statement(coin_expiry_at: datetime | None) -> str:
    if coin_expiry_at is None:
        return NO_EXPIRY_SET
    return f"Coins are valid until {local_text(coin_expiry_at)} and have no value after that."


def _version_1(coin_expiry_at: datetime | None) -> Terms:
    return Terms(1, (expiry_statement(coin_expiry_at), REFUND, CONVERSION, AVAILABILITY))


_BUILDERS = {1: _version_1}
assert TERMS_VERSION in _BUILDERS  # noqa: S101  (a version without a builder is a programming error)


def for_version(version: int, coin_expiry_at: datetime | None) -> Terms:
    """The terms of `version`, with the expiry that was shown (a record regenerates what it was shown)."""
    return _BUILDERS[version](coin_expiry_at)


def current(*, coin_expiry_at: datetime | None) -> Terms:
    return for_version(TERMS_VERSION, coin_expiry_at)
