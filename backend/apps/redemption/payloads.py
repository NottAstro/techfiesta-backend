"""Response bodies of the redemption routes (4.12a plan section 8.2). Coins and units are integers, times are
ISO 8601 with an offset, and no internal id is shown. The QR token and the code of a finished redemption never
appear; a vendor body never carries a balance or a contact value (FR-RDM-17)."""

from __future__ import annotations

from datetime import datetime

from .models import Allocation, InventoryItem, Redemption, StockMovement, Vendor


def iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def stall_public(vendor: Vendor) -> dict:
    return {
        "ref": vendor.ref,
        "stall_name": vendor.stall_name,
        "location": vendor.location,
        "operating_hours": vendor.operating_hours,
    }


def item_offer(item: InventoryItem, *, in_stock: bool) -> dict:
    return {
        "ref": item.ref,
        "name": item.name,
        "description": item.description,
        "category": item.category,
        "price_coins": item.price_coins,
        "in_stock": in_stock,
    }


def participant_redemption(row: Redemption, now: datetime) -> dict:
    """`row` comes from `selectors.redemptions()` (annotated). The code shows only while PENDING and
    unexpired."""
    live = row.state == "PENDING" and row.expires_at > now
    return {
        "ref": row.ref,
        "state": row.state,
        "code": row.code if live else None,
        "stall": stall_public(row.vendor),
        "item": {
            "ref": row.item.ref,
            "name": row.item.name,
            "description": row.item.description,
            "category": row.item.category,
            "price_coins": row.item.price_coins,
        },
        "price_coins": row.price_coins,
        "created_at": iso(row.created_at),
        "expires_at": iso(row.expires_at),
        "confirmed_at": iso(row.confirmed_at),
        "cancelled_at": iso(row.cancelled_at),
        "expired_at": iso(row.expired_at),
        "transaction_id": row.transaction_ref,
    }


def handover_row(row: Redemption) -> dict:
    """What a stall sees of a waiting redemption: the participant's name and the item only (FR-RDM-17)."""
    return {
        "redemption": row.ref,
        "participant_name": row.participant.full_name,
        "item": {"ref": row.item.ref, "name": row.item.name, "category": row.item.category},
        "price_coins": row.price_coins,
        "created_at": iso(row.created_at),
        "expires_at": iso(row.expires_at),
    }


def vendor_own(vendor: Vendor) -> dict:
    return {**stall_public(vendor), "state": vendor.state, "qr_rotated_at": iso(vendor.qr_rotated_at)}


def vendor_operator_own(vendor: Vendor) -> dict:
    """Stall summary for an assigned Volunteer: never reveals `qr_rotated_at` (§D.3)."""
    return {**stall_public(vendor), "state": vendor.state}


def vendor_redemption_row(row: Redemption, *, include_operator: bool) -> dict:
    """Participant name and item only (FR-RDM-17, AT-RDM-11); `operator` is omitted for OPERATOR callers."""
    body = {
        "redemption": row.ref,
        "participant_name": row.participant.full_name,
        "item": {"ref": row.item.ref, "name": row.item.name, "category": row.item.category},
        "price_coins": row.price_coins,
        "state": row.state,
        "created_at": iso(row.created_at),
        "confirmed_at": iso(row.confirmed_at),
        "method": row.confirm_method,
    }
    if include_operator:
        body["operator"] = None if row.operator_account is None else {"name": row.operator_account.full_name}
    return body


def low_stock(remaining: int, threshold: int) -> bool:
    return remaining < threshold


def vendor_inventory_row(item: InventoryItem, allocation: Allocation) -> dict:
    per_vendor = item.stock_scope == "PER_VENDOR"
    remaining = allocation.stock_remaining if per_vendor else item.stock_remaining
    reserved = allocation.reserved if per_vendor else item.reserved
    return {
        "item": {"ref": item.ref, "name": item.name, "category": item.category},
        "scope": item.stock_scope,
        "stock_remaining": remaining,
        "reserved": reserved,
        "low_stock": low_stock(remaining, item.low_stock_threshold),
        "out_of_stock": remaining == 0,
    }


def movement_row(movement: StockMovement) -> dict:
    vendor = movement.vendor
    return {
        "ref": movement.ref,
        "kind": movement.kind,
        "direction": movement.direction,
        "quantity": movement.quantity,
        "vendor": None if vendor is None else {"ref": vendor.ref, "stall_name": vendor.stall_name},
        "reason": movement.reason,
        "created_at": iso(movement.created_at),
    }
