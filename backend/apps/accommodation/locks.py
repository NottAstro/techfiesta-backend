"""The lock order of accommodation (plan section 6.1): G1 accounts (ascending pk, one statement per row), then
G11a the settings row, then the option row, then G12 the application, occupants and recorded genders.

Never `FOR UPDATE` on an application, occupant or settings row: no non-partial unique column ever changes, so
every UPDATE is `FOR NO KEY UPDATE`. `skip_locked` is the sweep's: it never waits."""

from __future__ import annotations

from collections.abc import Iterable

from django.db import connection

KEY_SHARE = "FOR KEY SHARE"
SHARE = "FOR SHARE"
NO_KEY_UPDATE = "FOR NO KEY UPDATE"


def _require_transaction() -> None:
    if not connection.in_atomic_block:
        raise RuntimeError("Accommodation rows are locked inside transaction.atomic().")


def lock_row(table: str, column: str, value: object, mode: str, *, skip_locked: bool = False) -> bool:
    _require_transaction()
    suffix = " SKIP LOCKED" if skip_locked else ""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT 1 FROM {table} WHERE {column} = %s {mode}{suffix}", [value])  # noqa: S608
        return cursor.fetchone() is not None


def lock_accounts(
    account_ids: Iterable[int], *, actor_id: int | None = None, skip_locked: bool = False
) -> bool:
    """G1: the named accounts `FOR KEY SHARE`, the actor (when it is another account) `FOR SHARE`, in
    ascending pk, one statement per row. False when a row is absent or (with `skip_locked`) busy."""
    wanted = {int(pk): KEY_SHARE for pk in account_ids}
    if actor_id is not None:
        wanted[int(actor_id)] = SHARE if actor_id not in wanted else wanted[int(actor_id)]
    for pk in sorted(wanted):
        if not lock_row("accounts_account", "id", pk, wanted[pk], skip_locked=skip_locked):
            return False
    return True


def lock_settings(mode: str = NO_KEY_UPDATE) -> None:
    """G11a: the settings row. Every submission, settings change and preference change takes it first."""
    lock_row("accommodation_settings", "id", 1, mode)


def lock_option(code: str) -> bool:
    return lock_row("accommodation_genderoption", "code", code, NO_KEY_UPDATE)


def lock_application(pk: int, *, skip_locked: bool = False) -> bool:
    return lock_row("accommodation_application", "id", pk, NO_KEY_UPDATE, skip_locked=skip_locked)
