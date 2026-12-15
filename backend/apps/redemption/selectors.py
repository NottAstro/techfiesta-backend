"""Reads for the redemption slice (4.12a plan sections 6, 8; RD-25). No write, no lock; the views wrap the
multi-read ones in `read_snapshot()` (TD-36)."""

from __future__ import annotations

from datetime import datetime

from django.db.models import F, OuterRef, Subquery

from apps.ledger import clock
from apps.ledger.models import LedgerEntry

from .models import Allocation, InventoryItem, Redemption, Vendor


def redemptions():
    """Redemptions with their stall and item, the hold's expiry and the hold entry's `TX-` reference."""
    return Redemption.objects.select_related("vendor", "item").annotate(
        expires_at=F("hold__expires_at"),
        transaction_ref=Subquery(LedgerEntry.objects.filter(pk=OuterRef("hold_entry_id")).values("ref")[:1]),
    )


def participant_redemption(participant_id: int, ref: str) -> Redemption | None:
    return redemptions().filter(participant_id=participant_id, ref=ref).first()


def participant_redemptions(participant_id: int):
    return redemptions().filter(participant_id=participant_id).order_by("-created_at", "-id")


def stall_of(account_id: int) -> Vendor | None:
    return Vendor.objects.filter(account_id=account_id).first()


def vendor_redemptions(
    vendor_id: int,
    *,
    state: str | None = None,
    method: str | None = None,
    operator_account_id: int | None = None,
    since: datetime | None = None,
):
    """Paged vendor redemptions queryset (`O-5a` scoping when `operator_account_id` + `since` are given)."""
    qs = (
        Redemption.objects.select_related("participant", "item", "operator_account")
        .filter(vendor_id=vendor_id)
        .order_by("-created_at", "-id")
    )
    if state is not None:
        qs = qs.filter(state=state)
    if method is not None:
        qs = qs.filter(confirm_method=method)
    if operator_account_id is not None:
        qs = qs.filter(state="CONFIRMED", operator_account_id=operator_account_id)
    if since is not None:
        qs = qs.filter(confirmed_at__gte=since)
    return qs


def pool_remaining(item: InventoryItem, allocation: Allocation) -> int:
    """Free units in the pool a start draws on: the item's for PLATFORM stock, the stall's for PER_VENDOR."""
    return allocation.stock_remaining if item.stock_scope == "PER_VENDOR" else item.stock_remaining


def pending_at(vendor_id: int, now: datetime):
    """PENDING redemptions at a stall whose hold has not expired, oldest first (FR-RDM-12c)."""
    return (
        redemptions()
        .select_related("participant")
        .filter(vendor_id=vendor_id, state="PENDING", hold__expires_at__gt=now)
        .order_by("created_at", "id")
    )


def database_now() -> datetime:
    return clock.posting_instant()


def remaining_stock_value() -> int:
    """RD-25 (4.11b's FR-TOP-6a): the sum over live items of free units times price, in coins. PER_VENDOR
    items
    count each active stall's free units."""
    total = 0
    for item in InventoryItem.objects.filter(archived_at__isnull=True):
        if item.stock_scope == "PER_VENDOR":
            free = sum(
                Allocation.objects.filter(item_id=item.pk, active=True).values_list(
                    "stock_remaining", flat=True
                )
            )
        else:
            free = item.stock_remaining
        total += free * item.price_coins
    return total


def vendors_with_counts():
    """Stalls with their account and the number of live items assigned (the admin list, one query)."""
    from django.db.models import Count, IntegerField, Subquery, Value
    from django.db.models.functions import Coalesce

    assigned = (
        Allocation.objects.filter(vendor_id=OuterRef("pk"), active=True, item__archived_at__isnull=True)
        .values("vendor_id")
        .annotate(n=Count("pk"))
        .values("n")
    )
    return Vendor.objects.select_related("account").annotate(
        item_count=Coalesce(Subquery(assigned, output_field=IntegerField()), Value(0))
    )


def stock_rows(
    *,
    low: bool | None,
    out: bool | None,
    archived: bool,
    vendor_ref: str | None,
    category: str | None,
) -> tuple[list[dict], dict]:
    """One row per pool (FR-RDM-18, 24): a PLATFORM item is one row, a PER_VENDOR item one row per active
    stall. `archived` includes archived items. The summary counts the pools that match the stall, category and
    archive filters, whatever `low` and `out` say, so the banner shows the whole picture (AT-RDM-15)."""
    items = InventoryItem.objects.order_by("name", "id")
    if not archived:
        items = items.filter(archived_at__isnull=True)
    if category:
        items = items.filter(category=category)
    rows: list[dict] = []
    for item in items:
        allocations = Allocation.objects.filter(item_id=item.pk, active=True).select_related("vendor")
        if vendor_ref:
            allocations = allocations.filter(vendor__ref=vendor_ref)
        allocations = list(allocations.order_by("vendor__ref"))
        if item.stock_scope == "PER_VENDOR":
            pools = [(allocation.vendor, allocation) for allocation in allocations]
        elif vendor_ref and not allocations:
            pools = []
        else:
            pools = [(None, item)]
        for vendor, pool in pools:
            rows.append(
                {
                    "item": {"ref": item.ref, "name": item.name, "category": item.category},
                    "scope": item.stock_scope,
                    "vendor": None
                    if vendor is None
                    else {"ref": vendor.ref, "stall_name": vendor.stall_name},
                    "stock_remaining": pool.stock_remaining,
                    "reserved": pool.reserved,
                    "low_stock_threshold": item.low_stock_threshold,
                    "low_stock": pool.stock_remaining < item.low_stock_threshold,
                    "out_of_stock": pool.stock_remaining == 0,
                }
            )
    summary = {
        "low_stock": sum(1 for row in rows if row["low_stock"]),
        "out_of_stock": sum(1 for row in rows if row["out_of_stock"]),
    }
    if low is not None:
        rows = [row for row in rows if row["low_stock"] is low]
    if out is not None:
        rows = [row for row in rows if row["out_of_stock"] is out]
    return rows, summary
