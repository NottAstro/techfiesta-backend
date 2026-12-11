"""The member lookup and its one budget (4.6c1 TM-8, TM-9; FR-TEAM-23 to 25, NFR-SEC-10, FR-API-22).

`GET /api/teams/lookup?key=` answers with the person's name and account state and NOTHING else (FR-API-22;
review H-2): no eligibility, exclusivity or type verdict, which would let any participant read another's
profile. Those verdicts reach the leader through the calls that are allowed to carry them: the dry run
(`POST /api/registrations/validate`), the invite and the checkout. A `PENDING_OTP` account's name is
unverified, so it is never returned (review L-1).

THE BUDGET. Every key resolution by an account counts against one per-account budget (a lookup, an invite, and
each distinct key of `validate` and of a submit): each is an enumeration oracle. A key already resolved by the
same account in the current window is free (review M-1), so a leader of a large team who validates twice and
submits pays once per member. It is charged before any transaction, never refunded (a refusal by this limiter
undoes only its own charge), and fails closed: 429 with `Retry-After`, or 503 when the store is down (SD-40).
Only keyed hashes reach the store (SD-41).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from apps.accounts import throttles
from apps.accounts.models import AccountState
from apps.core.errors import ApiError, ErrorCode

from . import keys
from .selection import Selection


def limiter() -> throttles.DistinctKeyLimiter:
    return throttles.DistinctKeyLimiter(throttles.TEAM_LOOKUPS_PER_ACCOUNT)


def charge(account_id: int, member_keys: Iterable[keys.Key]) -> int:
    """Charge the distinct keys not yet seen by this account this window; 429 past the limit."""
    values = [key.value for key in member_keys]
    if not values:
        return 0
    return limiter().charge(account_id, values)


def charge_selection(account_id: int, entries: Selection) -> None:
    """The dry run and the submit: every distinct member key of every team entry, once."""
    charge(account_id, [key for entry in entries.entries if entry.team for key in entry.team.keys])


@dataclass(frozen=True)
class Found:
    key_type: str
    found: bool
    name: str | None
    account_state: str | None
    can_hold: bool

    def as_json(self) -> dict:
        return {
            "key_type": self.key_type,
            "found": self.found,
            "name": self.name,
            "account_state": self.account_state,
            "can_hold": self.can_hold,
        }


def parse_or_400(raw: object) -> keys.Key:
    key = keys.parse(raw)
    if key is None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={"key": keys.KEY_MESSAGE},
        )
    return key


def describe(resolution: keys.Resolution) -> Found:
    """The lookup answer for a resolution: name and account state only (FR-API-22)."""
    kind = resolution.key.kind.value
    account = resolution.account
    if account is None:
        return Found(kind, False, None, None, can_hold=resolution.key.kind == keys.KeyType.SAP)
    if account.state == AccountState.PENDING_OTP:  # review L-1: an unverified sign-up's name is not shown
        return Found(kind, True, None, AccountState.PENDING_OTP.value, can_hold=True)
    return Found(kind, True, account.full_name, account.state, can_hold=False)


def lookup(*, account_id: int, raw_key: object) -> Found:
    """Charge, then one plain read. Writes nothing and records nothing (no audit row, no log of the key)."""
    key = parse_or_400(raw_key)
    charge(account_id, [key])
    return describe(keys.resolve(key))
