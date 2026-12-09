"""The active-Admin set: its advisory lock and the last-Admin guard (Phase 2 Task 10; TB-69; D-1, D-2, D-7).

**Active Admin (D-1):** a staff account with role `ADMIN`, state `ACTIVE` and any security state except
`PENDING_PASSWORD_SETUP` (`MUST_CHANGE_PASSWORD` and `FORCE_PASSWORD_RESET` still count).

**Lock (D-2):** one PostgreSQL transaction-scoped advisory lock with a stable, namespaced key. Every operation
that can change active-Admin membership takes it as the **first** lock of its transaction (before any account,
token or other row lock, never after one) and holds it until commit or rollback:

| Operation | Module |
|---|---|
| Creating an Admin account | `services/staff_accounts.create_staff_account` |
| Suspending, reinstating, changing a role | `services/staff_accounts` |
| Initial password setup | `services/password.complete_setup` |
| Setup link or temporary password issue | `services/staff_credentials.issue_credentials` |
| Forced reset (AUD-30, AUD-32) | `services/staff_credentials.force_reset` |
| `create_first_admin` (Task 10, T10-D) | management command |

Forced reset never changes membership either, but it takes the lock (AUD-32, AUD-30): it locks a staff row
that membership operations lock and its audit insert takes KEY SHARE on the acting Admin (deadlock, AUD-32),
and it reduces an Admin's authority, which the AUD-30 actor re-read relies on being serialised. Password
change and reset completion never change membership (their account already counts, before and after), so they
do not take it.

**Guard (TB-69, D-7):** under the lock, an operation that would take an active Admin out of the set first
counts the other active Admins; if there are none, it is refused 409 `VALIDATION_FAILED` and writes nothing.
Each count is a fresh statement after the lock was granted, so it sees every change committed by an earlier
holder.
"""

from __future__ import annotations

import hashlib

from django.db import connection

from apps.core.errors import ApiError, ErrorCode

from .models import Account, AccountState, ParticipantType, Role, SecurityState

ADMIN_SET_LOCK_NAME = "techfiesta.accounts.admin_set"
# A signed 64-bit key from the namespaced name: the first 8 bytes of its SHA-256. Never change it: every
# caller, in every process, must take the same lock.
ADMIN_SET_LOCK_KEY = int.from_bytes(
    hashlib.sha256(ADMIN_SET_LOCK_NAME.encode()).digest()[:8], "big", signed=True
)
LAST_ADMIN_MESSAGE = "This is the last active Admin."


def after_lock() -> None:
    """Called right after the lock is granted. A no-op; concurrency tests replace it to pause a holder."""


def lock_admin_set() -> None:
    """Take the active-Admin lock for the rest of the current transaction (blocks while another holds it)."""
    if not connection.in_atomic_block:
        raise RuntimeError("lock_admin_set must run inside a transaction, as the first lock it takes.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [ADMIN_SET_LOCK_KEY])
    after_lock()


def is_active_admin(account: Account) -> bool:
    return (
        account.participant_type == ParticipantType.STAFF
        and account.role == Role.ADMIN
        and account.state == AccountState.ACTIVE
        and account.security_state != SecurityState.PENDING_PASSWORD_SETUP
    )


def count_active_admins(*, excluding: int | None = None) -> int:
    admins = Account.objects.filter(
        participant_type=ParticipantType.STAFF, role=Role.ADMIN, state=AccountState.ACTIVE
    ).exclude(security_state__exact=SecurityState.PENDING_PASSWORD_SETUP)  # a read (the AT-ACC-51 scan)
    if excluding is not None:
        admins = admins.exclude(pk=excluding)
    return admins.count()


class LastActiveAdmin(ApiError):
    def __init__(self) -> None:
        super().__init__(
            ErrorCode.VALIDATION_FAILED,
            "This change would leave no active Admin.",
            status=409,
            errors={"account": LAST_ADMIN_MESSAGE},
        )


def guard_last_active_admin(target: Account) -> None:
    """Refuse (409) taking `target` out of the active-Admin set when no other active Admin remains (TB-69).

    Call under `lock_admin_set()` with the target row locked, before writing anything."""
    if is_active_admin(target) and count_active_admins(excluding=target.pk) == 0:
        raise LastActiveAdmin
