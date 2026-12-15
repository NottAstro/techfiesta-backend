"""The inventory side of the lock order (4.12a plan section 5.3; RD-12).

G11 is the stock: the stall, then the item, then the allocation; G12 is the redemption row, then the hold
(taken by the engine). One row per statement. A transaction takes G1 and G3 (`engine.lock()`) before any of
these and never waits on a lower level after a higher one. `skip_locked` is the expiry job's: it never waits.

Two hooks let a race pause a holder (a no-op in production).
"""

from __future__ import annotations

from django.db import connection

from apps.ledger.errors import LedgerMisuse

KEY_SHARE = "FOR KEY SHARE"
SHARE = "FOR SHARE"
NO_KEY_UPDATE = "FOR NO KEY UPDATE"
UPDATE = "FOR UPDATE"

_TABLES = {
    "vendor": "redemption_vendor",
    "item": "redemption_inventoryitem",
    "allocation": "redemption_allocation",
    "redemption": "redemption_redemption",
    "operator": "redemption_stalloperator",
}


def after_stock_locked() -> None:
    """Called once the stall, item and allocation rows are locked. A no-op; race tests replace it."""


def after_redemption_locked() -> None:
    """Called once the redemption row is locked. A no-op; race tests replace it."""


def _lock(kind: str, pk: int, mode: str, *, skip_locked: bool) -> bool:
    if not connection.in_atomic_block:
        raise LedgerMisuse("Redemption rows are locked inside transaction.atomic().")
    suffix = " SKIP LOCKED" if skip_locked else ""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT id FROM {_TABLES[kind]} WHERE id = %s {mode}{suffix}", [pk])  # noqa: S608
        return cursor.fetchone() is not None


def lock_operator(pk: int, mode: str = SHARE, *, skip_locked: bool = False) -> bool:
    return _lock("operator", pk, mode, skip_locked=skip_locked)


def lock_vendor(pk: int, mode: str = SHARE, *, skip_locked: bool = False) -> bool:
    return _lock("vendor", pk, mode, skip_locked=skip_locked)


def lock_item(pk: int, *, skip_locked: bool = False) -> bool:
    return _lock("item", pk, NO_KEY_UPDATE, skip_locked=skip_locked)


def lock_allocation(pk: int, *, skip_locked: bool = False) -> bool:
    return _lock("allocation", pk, NO_KEY_UPDATE, skip_locked=skip_locked)


def lock_stock(
    *, vendor_id: int, item_id: int, allocation_id: int, vendor_mode: str, skip_locked=False
) -> bool:
    """G11 in order: the stall, the item, the allocation. False when a row is absent or (with
    `skip_locked`) busy. The allocation is locked for every scope: it is the assignment the checks read."""
    if not lock_vendor(vendor_id, vendor_mode, skip_locked=skip_locked):
        return False
    if not lock_item(item_id, skip_locked=skip_locked):
        return False
    if not lock_allocation(allocation_id, skip_locked=skip_locked):
        return False
    after_stock_locked()
    return True


def lock_redemption(pk: int, *, skip_locked: bool = False) -> bool:
    found = _lock("redemption", pk, NO_KEY_UPDATE, skip_locked=skip_locked)
    if found:
        after_redemption_locked()
    return found
