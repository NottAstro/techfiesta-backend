"""Check V-1's view of the vendor reconciliation (FR-ANL-18, FR-RDM-27; plan 4.14b2 steps 4 to 8). READ ONLY.

The source is `redemption.services.settlement.reconcile()` unchanged. A subject key names the money AND its
figures:

* `VENDOR:<VN-ref>:<IT-ref>:<fp>`: a divergent (stall, item) row. `fp` is 12 hex characters of the
  SHA-256 of every figure and flag in the row, so a later movement on the same pair gives a NEW key: an old
  note can never cover new money (this amends RC-3's plain key).
* `VENDOR:UNATTRIBUTED:<TX-ref>`: a redemption debit no redemption row points at.

`memo()` lets one evaluation (the checks, the report and its outstanding list, all in one snapshot) walk the
redemptions once. Outside a memo every call reads afresh."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from apps.core.db.snapshot import read_snapshot
from apps.redemption.services import settlement

UNATTRIBUTED = "UNATTRIBUTED_DEBIT"
NAMES = ("stall", "item")  # who the row is about, already in the key; everything else is a figure


@dataclass(frozen=True)
class VendorFacts:
    rows: tuple[dict, ...]  # divergent rows and unattributed debits, each with `subject_key`, in key order
    counts: dict[str, int]

    @property
    def keys(self) -> dict[str, str]:
        """subject key -> class (the row's divergent flags, or `UNATTRIBUTED_DEBIT`)."""
        return {row["subject_key"]: row["class"] for row in self.rows}


_memo: ContextVar[dict | None] = ContextVar("reconciliation_vendor_memo", default=None)


@contextmanager
def memo() -> Iterator[None]:
    """Read the vendor facts at most once inside this block. Use it only around reads of ONE snapshot."""
    token = _memo.set({})
    try:
        yield
    finally:
        _memo.reset(token)


def fingerprint(row: dict) -> str:
    figures = {name: value for name, value in row.items() if name not in NAMES}
    text = json.dumps(figures, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()[:12]


def collect() -> VendorFacts:
    held = _memo.get()
    if held is None:
        return _read()
    if "facts" not in held:
        held["facts"] = _read()
    return held["facts"]


def _read() -> VendorFacts:
    with read_snapshot():
        report = settlement.reconcile(divergent=True)
        unattributed = settlement.unattributed_debit_refs()
    rows = []
    for row in report["results"]:
        stall = (row["stall"] or {}).get("ref", "PLATFORM")
        rows.append(
            {
                "subject_key": f"VENDOR:{stall}:{row['item']['ref']}:{fingerprint(row)}",
                "class": ",".join(f for f in row["flags"] if f in settlement.DIVERGENT_FLAGS),
                "stall": None if row["stall"] is None else row["stall"]["ref"],
                "item": row["item"]["ref"],
                "entry": None,
                "flags": row["flags"],
                "coins_net": row["coins_net"],
                "expected_coins": row["expected_coins"],
                "difference_coins": row["difference_coins"],
                "units_dispensed": row["units_dispensed"],
            }
        )
    for ref in unattributed:
        rows.append(
            {
                "subject_key": f"VENDOR:UNATTRIBUTED:{ref}",
                "class": UNATTRIBUTED,
                "stall": None,
                "item": None,
                "entry": ref,
                "flags": [UNATTRIBUTED],
                "coins_net": None,
                "expected_coins": None,
                "difference_coins": None,
                "units_dispensed": None,
            }
        )
    rows.sort(key=lambda r: r["subject_key"])
    summary = report["summary"]
    counts = {
        "rows": summary["rows"],
        "divergent_rows": summary["divergent_rows"],
        "adjusted_rows": summary["adjusted_rows"],
        "unattributed_debits": len(unattributed),
    }
    return VendorFacts(tuple(rows), counts)
