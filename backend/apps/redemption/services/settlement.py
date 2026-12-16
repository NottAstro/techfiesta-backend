"""Vendor settlement, reconciliation and exports (4.12b1 plan sections 3 to 5; FR-RDM-25 to 28, FR-ANL-18,
FR-ANL-21, FR-ANL-22; CADO-10).

Everything here is READ-ONLY. The coin side comes from the ledger (the `REDEMPTION_DEBIT`, `VENDOR_SETTLEMENT`
and `REVERSAL` entries a redemption points at) and the stock side from the append-only movement log (DISPENSE,
WRITE_OFF, CORRECTION), never from the item counters, so a divergence is a real signal. The tolerance is zero
(CADO-10). The callers wrap each report in `read_snapshot()` (TD-36), so both sides describe one instant.

The only writer in this module is `export_*`, which appends one audit row (`redemption.*_exported`).
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Iterable

from django.db import transaction
from django.db.models import Exists, IntegerField, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.csv_export import BOM, safe_cell
from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.ledger.models import LedgerEntry
from apps.ledger.types import Direction, EntryType

from .. import payloads
from ..constants import CATEGORIES
from ..errors import invalid
from ..models import Allocation, InventoryItem, Redemption, StockMovement, Vendor

FLAG_COINS_WITHOUT_STOCK = "COINS_WITHOUT_STOCK"
FLAG_STOCK_WITHOUT_COINS = "STOCK_WITHOUT_COINS"
FLAG_AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
FLAG_STOCK_ADJUSTED = "STOCK_ADJUSTED"  # listed and flagged, not divergent (CADO-10)
DIVERGENT_FLAGS = (FLAG_COINS_WITHOUT_STOCK, FLAG_STOCK_WITHOUT_COINS, FLAG_AMOUNT_MISMATCH)
ADJUSTMENT_KINDS = ("WRITE_OFF", "CORRECTION")


# --- The per-redemption facts ----------------------------------------------------------------------------


def _entry_amount(column: str, entry_type: EntryType):
    return Subquery(
        LedgerEntry.objects.filter(pk=OuterRef(column), type=entry_type.value).values("amount")[:1],
        output_field=IntegerField(),
    )


def _facts(vendor_id: int | None = None) -> list[dict]:
    """One dict per redemption that has any coin or stock effect: the ledger amounts and the dispensed units,
    each read from its own table. A redemption with none (PENDING, CANCELLED, EXPIRED) is not a fact."""
    dispensed = StockMovement.objects.filter(redemption_id=OuterRef("pk"), kind="DISPENSE")
    rows = (
        Redemption.objects.annotate(
            has_dispense=Exists(dispensed),
            debit_amount=_entry_amount("debit_entry_id", EntryType.REDEMPTION_DEBIT),
            settlement_amount=_entry_amount("settlement_entry_id", EntryType.VENDOR_SETTLEMENT),
            reversed_amount=Coalesce(
                Subquery(
                    LedgerEntry.objects.filter(
                        # `type__in`, not `type=`: this only READS reversals (the 4.4b posting guard scans
                        # for `type=<correction type>` keywords)
                        type__in=(EntryType.REVERSAL.value,),
                        direction=Direction.CREDIT.value,
                        linked_entry_id=OuterRef("debit_entry_id"),
                    )
                    .values("linked_entry_id")
                    .annotate(total=Sum("amount"))
                    .values("total")[:1],
                    output_field=IntegerField(),
                ),
                0,
            ),
            dispensed_units=Coalesce(
                Subquery(
                    dispensed.values("redemption_id").annotate(total=Sum("quantity")).values("total")[:1],
                    output_field=IntegerField(),
                ),
                0,
            ),
        )
        .filter(Q(debit_entry_id__isnull=False) | Q(settlement_entry_id__isnull=False) | Q(has_dispense=True))
        .order_by("id")
    )
    if vendor_id is not None:
        rows = rows.filter(vendor_id=vendor_id)
    return [
        {
            "vendor_id": r.vendor_id,
            "item_id": r.item_id,
            "price": r.price_coins,
            "debit": r.debit_amount,
            "settlement": r.settlement_amount,
            "reversed": r.reversed_amount,
            "units": r.dispensed_units,
        }
        for r in rows.iterator(chunk_size=2000)
    ]


def _flags_of(fact: dict) -> set[str]:
    """What is wrong with one redemption, judged on independent facts (tolerance zero)."""
    flags: set[str] = set()
    debit, units = fact["debit"], fact["units"]
    if debit is not None and units == 0:
        flags.add(FLAG_COINS_WITHOUT_STOCK)
    if units > 0 and debit is None:
        flags.add(FLAG_STOCK_WITHOUT_COINS)
    if debit is not None and units > 0:
        net = debit - fact["reversed"]
        if net <= 0:
            flags.add(FLAG_STOCK_WITHOUT_COINS)  # the coins went back, the stock did not (D-6)
        elif net != fact["price"] * units:
            flags.add(FLAG_AMOUNT_MISMATCH)
    if (fact["settlement"] is not None or debit is not None) and fact["settlement"] != debit:
        flags.add(FLAG_AMOUNT_MISMATCH)  # the stall's settlement entry disagrees with the debit
    return flags


def _adjustments(vendor_id: int | None = None) -> dict[tuple[int | None, int], dict[str, int]]:
    """Stock that left or was corrected outside a handover, per (stall or None, item)."""
    moves = StockMovement.objects.filter(kind__in=ADJUSTMENT_KINDS)
    if vendor_id is not None:
        moves = moves.filter(vendor_id=vendor_id)
    totals: dict[tuple[int | None, int], dict[str, int]] = defaultdict(
        lambda: {"written_off_units": 0, "corrected_down_units": 0, "corrected_up_units": 0}
    )
    for move in moves.values("vendor_id", "item_id", "kind", "direction").annotate(total=Sum("quantity")):
        bucket = totals[(move["vendor_id"], move["item_id"])]
        if move["kind"] == "WRITE_OFF":
            bucket["written_off_units"] += move["total"]
        elif move["direction"] == "DOWN":
            bucket["corrected_down_units"] += move["total"]
        else:
            bucket["corrected_up_units"] += move["total"]
    return totals


# --- Settlement (FR-RDM-25, 26, 27) ----------------------------------------------------------------------


def _item_index() -> dict[int, InventoryItem]:
    return {item.pk: item for item in InventoryItem.objects.all()}


def _stall_figures(facts: Iterable[dict], items: dict[int, InventoryItem]) -> dict:
    completed = coins = reversed_coins = units = 0
    by_item: dict[int, int] = defaultdict(int)
    by_category: dict[str, int] = {name: 0 for name in CATEGORIES}
    for fact in facts:
        if fact["settlement"] is not None:
            completed += 1
            coins += fact["settlement"]
        reversed_coins += fact["reversed"]
        units += fact["units"]
        if fact["units"]:
            by_item[fact["item_id"]] += fact["units"]
            by_category[items[fact["item_id"]].category] += fact["units"]
    return {
        "redemptions_completed": completed,
        "coins_redeemed": coins,
        "coins_reversed": reversed_coins,
        "items_dispensed": {
            "total": units,
            "by_category": [{"category": name, "units": by_category[name]} for name in CATEGORIES],
            "by_item": [
                {
                    "item": {"ref": items[item_id].ref, "name": items[item_id].name},
                    "units": by_item[item_id],
                }
                for item_id in sorted(by_item, key=lambda i: (items[i].name, i))
            ],
        },
    }


def vendor_settlement(vendor: Vendor) -> dict:
    """The stall's OWN settlement (FR-RDM-26): its count, coins and items, and the stock it still holds.
    Nothing about a participant, and nothing about another stall."""
    with read_snapshot():
        figures = _stall_figures(_facts(vendor.pk), _item_index())
        stock = [
            payloads.vendor_inventory_row(a.item, a)
            for a in Allocation.objects.filter(
                vendor_id=vendor.pk, active=True, item__archived_at__isnull=True
            )
            .select_related("item")
            .order_by("item__name", "item_id")
        ]
    return {
        "stall": {"ref": vendor.ref, "stall_name": vendor.stall_name},
        **figures,
        "stock": stock,
    }


def all_settlement() -> dict:
    """Settlement across all stalls (FR-RDM-27): one entry per stall, and the totals."""
    with read_snapshot():
        items = _item_index()
        by_vendor: dict[int, list[dict]] = defaultdict(list)
        for fact in _facts():
            by_vendor[fact["vendor_id"]].append(fact)
        stalls = []
        for vendor in Vendor.objects.order_by("ref"):
            figures = _stall_figures(by_vendor.get(vendor.pk, []), items)
            stalls.append(
                {
                    "stall": {"ref": vendor.ref, "stall_name": vendor.stall_name, "state": vendor.state},
                    **figures,
                }
            )
        everything = _stall_figures([f for facts in by_vendor.values() for f in facts], items)
    return {"results": stalls, "totals": everything}


# --- Reconciliation (FR-RDM-27, FR-ANL-18; AT-RDM-14) ----------------------------------------------------


def reconcile(*, divergent: bool | None = None, vendor_ref: str | None = None) -> dict:
    """Coins debited against stock dispensed, per (stall, item). One row per pair that has any effect or any
    adjustment; a PLATFORM pool's adjustments sit on a row with no stall."""
    with read_snapshot():
        vendors = {v.pk: v for v in Vendor.objects.all()}
        wanted_vendor = None
        if vendor_ref is not None:
            match = [v for v in vendors.values() if v.ref == vendor_ref]
            wanted_vendor = match[0].pk if match else -1
        items = _item_index()
        cells: dict[tuple[int | None, int], dict] = {}

        def cell(key: tuple[int | None, int]) -> dict:
            if key not in cells:
                cells[key] = {
                    "redemptions_completed": 0,
                    "coins_redeemed": 0,
                    "coins_debited": 0,
                    "coins_reversed": 0,
                    "units_dispensed": 0,
                    "expected_coins": 0,
                    "flags": set(),
                }
            return cells[key]

        for fact in _facts(wanted_vendor):
            row = cell((fact["vendor_id"], fact["item_id"]))
            if fact["settlement"] is not None:
                row["redemptions_completed"] += 1
                row["coins_redeemed"] += fact["settlement"]
            if fact["debit"] is not None:
                row["coins_debited"] += fact["debit"]
                row["coins_reversed"] += fact["reversed"]
            row["units_dispensed"] += fact["units"]
            row["expected_coins"] += fact["price"] * fact["units"]
            row["flags"] |= _flags_of(fact)
        for key, adjusted in _adjustments(wanted_vendor).items():
            row = cell(key)
            row.update(adjusted)
            if any(adjusted.values()):
                row["flags"].add(FLAG_STOCK_ADJUSTED)
        unattributed = _unattributed_debits() if wanted_vendor is None else None
    rows = []
    for (key_vendor, item_id), row in cells.items():
        row.setdefault("written_off_units", 0)
        row.setdefault("corrected_down_units", 0)
        row.setdefault("corrected_up_units", 0)
        row["coins_net"] = row["coins_debited"] - row["coins_reversed"]
        row["difference_coins"] = row["coins_net"] - row["expected_coins"]
        is_divergent = any(flag in row["flags"] for flag in DIVERGENT_FLAGS)
        item, stall = items[item_id], vendors.get(key_vendor)
        rows.append(
            {
                "stall": None if stall is None else {"ref": stall.ref, "stall_name": stall.stall_name},
                "item": {"ref": item.ref, "name": item.name, "category": item.category},
                **{k: v for k, v in row.items() if k != "flags"},
                "flags": sorted(row["flags"]),
                "divergent": is_divergent,
                "adjusted": FLAG_STOCK_ADJUSTED in row["flags"],
            }
        )
    rows.sort(key=lambda r: ((r["stall"] or {}).get("ref", ""), r["item"]["ref"]))
    summary = {
        "stalls": len({r["stall"]["ref"] for r in rows if r["stall"]}),
        "rows": len(rows),
        "divergent_rows": sum(1 for r in rows if r["divergent"]),
        "adjusted_rows": sum(1 for r in rows if r["adjusted"]),
        "unattributed_debits": unattributed,
    }
    if divergent is not None:
        rows = [r for r in rows if r["divergent"] is divergent]
    return {"results": rows, "summary": summary}


def _unattributed():
    """`REDEMPTION_DEBIT` entries of the redemption source that no redemption row points at: a coin movement
    the stall side cannot explain. Read, never repaired here."""
    pointed_at = Redemption.objects.filter(debit_entry_id=OuterRef("pk"))
    return LedgerEntry.objects.filter(
        type=EntryType.REDEMPTION_DEBIT.value, source_type="redemption"
    ).exclude(Exists(pointed_at))


def _unattributed_debits() -> int:
    return _unattributed().count()


def unattributed_debit_refs() -> list[str]:
    """Their `TX-` refs, for close-out check V-1 (4.14b2)."""
    return list(_unattributed().order_by("id").values_list("ref", flat=True))


# --- Exports (FR-RDM-28; FR-ANL-21, 22) ------------------------------------------------------------------

SETTLEMENT_COLUMNS = (
    "stall_ref", "stall_name", "item_ref", "item_name", "category", "redemptions_completed", "coins_redeemed",
    "coins_debited", "coins_reversed", "coins_net", "units_dispensed", "expected_coins", "difference_coins",
    "written_off_units", "corrected_down_units", "corrected_up_units", "divergent", "flags",
)  # fmt: skip
INVENTORY_COLUMNS = (
    "item_ref", "item_name", "category", "scope", "stall_ref", "stall_name", "stock_total", "stock_remaining",
    "reserved", "dispensed", "low_stock_threshold", "low_stock", "out_of_stock", "archived",
)  # fmt: skip


def _render(columns: tuple[str, ...], rows: Iterable[list[object]]) -> bytes:
    """Standard-library CSV, every cell neutralised against spreadsheet formulas (the audit export's helper),
    every field quoted, UTF-8 with a byte-order mark."""
    buffer = io.StringIO()
    buffer.write(BOM.decode("utf-8"))
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow([safe_cell(name) for name in columns])
    for row in rows:
        writer.writerow([safe_cell(cell) for cell in row])
    return buffer.getvalue().encode("utf-8")


def _settlement_rows(report: dict) -> list[list[object]]:
    return [
        [
            (r["stall"] or {}).get("ref", ""),
            (r["stall"] or {}).get("stall_name", ""),
            r["item"]["ref"],
            r["item"]["name"],
            r["item"]["category"],
            r["redemptions_completed"],
            r["coins_redeemed"],
            r["coins_debited"],
            r["coins_reversed"],
            r["coins_net"],
            r["units_dispensed"],
            r["expected_coins"],
            r["difference_coins"],
            r["written_off_units"],
            r["corrected_down_units"],
            r["corrected_up_units"],
            "yes" if r["divergent"] else "no",
            " ".join(r["flags"]),
        ]
        for r in report["results"]
    ]


def _inventory_rows() -> list[list[object]]:
    out: list[list[object]] = []
    for item in InventoryItem.objects.order_by("ref"):
        allocations = list(Allocation.objects.filter(item_id=item.pk, active=True).select_related("vendor"))
        if item.stock_scope == "PER_VENDOR":
            pools = [(a.vendor, a) for a in sorted(allocations, key=lambda a: a.vendor.ref)]
        else:
            pools = [(None, item)]
        for stall, pool in pools:
            out.append(
                [
                    item.ref,
                    item.name,
                    item.category,
                    item.stock_scope,
                    "" if stall is None else stall.ref,
                    "" if stall is None else stall.stall_name,
                    pool.stock_total,
                    pool.stock_remaining,
                    pool.reserved,
                    pool.dispensed,
                    item.low_stock_threshold,
                    "yes" if pool.stock_remaining < item.low_stock_threshold else "no",
                    "yes" if pool.stock_remaining == 0 else "no",
                    "yes" if item.archived_at is not None else "no",
                ]
            )
    return out


def _export(action: AuditAction, report: str, columns, build, *, actor, source_address: str | None) -> bytes:
    """Read, record the export, commit, then render (the audit export's order: the log may over-report an
    export, never under-report one). The read is the long statement of the module, so it alone gets 120 s
    (TD-22 inventory)."""
    with read_snapshot(), local_timeouts(statement=120):
        rows = build()
    with transaction.atomic():
        audit.record(
            action,
            actor=actor,
            correlation_id=audit.new_correlation_id(),
            source_address=source_address,
            metadata={"report": report, "row_count": len(rows)},
        )
    return _render(columns, rows)


def export_settlement(*, actor, source_address: str | None) -> bytes:
    return _export(
        AuditAction.REDEMPTION_SETTLEMENT_EXPORTED,
        "settlement",
        SETTLEMENT_COLUMNS,
        lambda: _settlement_rows(reconcile()),
        actor=actor,
        source_address=source_address,
    )


def export_inventory(*, actor, source_address: str | None) -> bytes:
    return _export(
        AuditAction.REDEMPTION_INVENTORY_EXPORTED,
        "inventory",
        INVENTORY_COLUMNS,
        _inventory_rows,
        actor=actor,
        source_address=source_address,
    )


def parse_flag(raw: str | None, name: str) -> bool | None:
    if raw is None:
        return None
    if raw not in ("true", "false"):
        raise invalid(name, "Use true or false.")
    return raw == "true"


def parse_vendor_ref(raw: str | None) -> str | None:
    from ..constants import REF_PATTERNS

    if raw is None:
        return None
    if not REF_PATTERNS["vendor"].fullmatch(raw):
        raise invalid("vendor", "Use a stall reference (VN-...).")
    return raw
