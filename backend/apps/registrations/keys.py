"""Member keys: parsing, normalising and resolving (4.6c1 TM-7, FR-TEAM-22, 23, 24, 33; ED-07, B-2).

A team member is named only by a SAP ID or a Unique User ID, never by a name (FR-TEAM-22). A key is parsed
before any query (pattern-checked, so a NUL or an over-long value is a 400, never a 500). Resolution is a
plain read:

* an ACTIVE participant account -> `BOUND`: an invitation bound to that account;
* a SAP ID with no account, or with a `PENDING_OTP` account -> `HELD`: a held slot, bound at activation
(ED-07;
  an unverified sign-up is not trusted with the slot, B-2);
* a Unique User ID with no account -> `NOT_FOUND` (it exists only after activation), no hold;
* a `SUSPENDED` (or otherwise not active) account -> `NOT_ACTIVE` (B-2).

A resolution is re-read under the locks (R-g): `signature()` is what must not change in between.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from apps.accounts.models import Account, AccountState, Role

MAX_KEY_LENGTH = 13  # "TF26-" + 8
SAP_PATTERN = re.compile(r"^[0-9]{8,12}$", re.ASCII)
UID_PATTERN = re.compile(r"^TF26-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
KEY_MESSAGE = "Enter a SAP ID or a Unique User ID."


class KeyType(StrEnum):
    SAP = "SAP"
    UID = "UID"


class Outcome(StrEnum):
    BOUND = "BOUND"
    HELD = "HELD"
    NOT_FOUND = "NOT_FOUND"
    NOT_ACTIVE = "NOT_ACTIVE"


@dataclass(frozen=True)
class Key:
    kind: KeyType
    value: str  # normalised: digits, or an upper-case Unique User ID


@dataclass(frozen=True)
class Resolution:
    key: Key
    outcome: Outcome
    account: (
        Account | None
    )  # BOUND: the ACTIVE account; HELD with a PENDING_OTP account, NOT_ACTIVE: that account

    @property
    def lock_account_id(self) -> int | None:
        """The account this resolution needs at G1: a bound invitee, or the `PENDING_OTP` account that a held
        slot waits for (its activation holds the row `FOR UPDATE`, so the two serialise, T5)."""
        return self.account.pk if self.account is not None and self.outcome != Outcome.NOT_ACTIVE else None

    def signature(self) -> tuple[str, int | None]:
        """What must be the same when the key is resolved again under the locks (R-g). A held slot is held
        whether the account is absent or still `PENDING_OTP`."""
        if self.outcome == Outcome.HELD:
            return (Outcome.HELD.value, None)
        return (self.outcome.value, self.account.pk if self.account is not None else None)


def parse(raw: Any) -> Key | None:
    """The key in `raw`, or None when it is not one. Checked before any query."""
    if not isinstance(raw, str) or len(raw) > MAX_KEY_LENGTH + 8:  # a little slack for the surrounding space
        return None
    value = raw.strip()
    if len(value) > MAX_KEY_LENGTH:
        return None
    if SAP_PATTERN.fullmatch(value):
        return Key(KeyType.SAP, value)
    upper = value.upper()
    if UID_PATTERN.fullmatch(upper):
        return Key(KeyType.UID, upper)
    return None


def resolve(key: Key) -> Resolution:
    """One plain read (TM-7). Staff and every non-participant account resolve like no account."""
    if key.kind == KeyType.SAP:
        account = Account.objects.filter(sap_id=key.value).first()
    else:
        account = Account.objects.filter(unique_user_id=key.value).first()
    if account is not None and account.role != Role.PARTICIPANT:
        account = None
    if account is None:
        outcome = Outcome.HELD if key.kind == KeyType.SAP else Outcome.NOT_FOUND
        return Resolution(key, outcome, None)
    if account.personal_data_purged_at is not None:  # 4.15b D-11: a purged person cannot be invited
        return Resolution(key, Outcome.NOT_ACTIVE, account)
    if account.state == AccountState.ACTIVE:
        return Resolution(key, Outcome.BOUND, account)
    if account.state == AccountState.PENDING_OTP and key.kind == KeyType.SAP:
        return Resolution(key, Outcome.HELD, account)
    if account.state == AccountState.PENDING_OTP:  # cannot happen (the ID is issued at activation): no key
        return Resolution(key, Outcome.NOT_FOUND, None)
    return Resolution(key, Outcome.NOT_ACTIVE, account)


def resolve_all(keys: list[Key]) -> dict[str, Resolution]:
    """Every distinct key, by its normalised value."""
    return {key.value: resolve(key) for key in keys}
