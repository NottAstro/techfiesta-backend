"""The records behind two dashboard figures, and behind their splits (FR-ANL-3, AT-ANL-06): the confirmed
redemptions and the ledger entries that issued coins. Each queryset is the one its figure counts, so an
unfiltered list reconciles with the figure.

A participant is named by Unique User ID only, as in the holds report: no name, contact detail or SAP ID. An
entry's free-text reason and its actor are not listed; the coin ledger's own entry lookup shows them to those
who may read it.
"""

from __future__ import annotations

from django.db.models import F, OuterRef, Subquery, Sum
from django.utils import timezone

from apps.ledger.models import LedgerEntry
from apps.redemption.models import Redemption

from . import circulation


def _when(value) -> str:
    return timezone.localtime(value).isoformat()


def _within(queryset, column: str, start, end):
    if start is not None:
        queryset = queryset.filter(**{f"{column}__gte": start})
    if end is not None:
        queryset = queryset.filter(**{f"{column}__lt": end})
    return queryset


def redemptions(*, vendor: str | None, item: str | None, start, end):
    """Newest confirmation first. CONFIRMED only: that is what "Total redemptions" counts."""
    queryset = Redemption.objects.filter(state="CONFIRMED")
    if vendor is not None:
        queryset = queryset.filter(vendor__ref=vendor)
    if item is not None:
        queryset = queryset.filter(item__ref=item)
    return _within(queryset, "confirmed_at", start, end)


def redemption_page_query(queryset):
    debit = LedgerEntry.objects.filter(pk=OuterRef("debit_entry_id")).values("ref")[:1]
    return queryset.values(
        "ref",
        "price_coins",
        "confirmed_at",
        "confirm_method",
        unique_user_id=F("participant__unique_user_id"),
        stall_ref=F("vendor__ref"),
        stall_name=F("vendor__stall_name"),
        item_ref=F("item__ref"),
        item_name=F("item__name"),
        transaction_id=Subquery(debit),
    ).order_by("-confirmed_at", "-id")


def redemption_row(row: dict) -> dict:
    return {
        "ref": row["ref"],
        "unique_user_id": row["unique_user_id"],
        "stall": {"ref": row["stall_ref"], "name": row["stall_name"]},
        "item": {"ref": row["item_ref"], "name": row["item_name"]},
        "coins": row["price_coins"],
        "confirm_method": row["confirm_method"],
        "confirmed_at": _when(row["confirmed_at"]),
        "transaction_id": row["transaction_id"],
    }


def issued_entries(*, line: str | None, start, end):
    return _within(LedgerEntry.objects.filter(circulation.issued_filter(line)), "created_at", start, end)


def issued_page_query(queryset):
    return queryset.values(
        "ref",
        "type",
        "direction",
        "balance_effect",
        "source_type",
        "created_at",
        unique_user_id=F("participant__unique_user_id"),
    ).order_by("-created_at", "-id")


def issued_row(row: dict) -> dict:
    line = circulation.line_for(row["type"], row["direction"])
    return {
        "transaction_id": row["ref"],
        "unique_user_id": row["unique_user_id"],
        "type": row["type"],
        "line": line,
        "line_label": circulation.LINES[line][0],
        "coins": row["balance_effect"],
        "source_type": row["source_type"],
        "created_at": _when(row["created_at"]),
    }


def total_coins(queryset, column: str) -> int:
    return int(queryset.aggregate(n=Sum(column))["n"] or 0)
