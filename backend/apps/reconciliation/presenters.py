# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The JSON of the reconciliation routes: refs, codes, amounts and counts only (B.6). Never a gateway
signature, a raw body, a name or an email of a participant."""

from __future__ import annotations

from . import acknowledgements, closeout, orders, runs, shortfalls
from .models import Item, Run
from .types import FLOWS


def iso(value) -> str | None:
    return value.isoformat() if value else None


def run_dict(run: Run, *, current: bool | None = None) -> dict:
    return {
        "ref": run.ref,
        "flow": run.flow,
        "scope": run.scope,
        "state": run.state,
        "since": iso(run.since),
        "until": iso(run.until),
        "counts": run.counts or {},
        "error_code": run.error_code,
        "requested_by": run.requested_by.full_name,
        "requested_at": iso(run.requested_at),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "current": runs.is_current(run) if current is None else current,
    }


def ack_dict(row) -> dict | None:
    if row is None:
        return None
    return {
        "subject_key": row.subject_key,
        "disposition": row.disposition,
        "created_at": iso(row.created_at),
        "note": int(row.subject_key.partition("#")[2] or 1),
    }


def item_dict(item: Item, effective: dict) -> dict:
    return {
        "class": item.klass,
        "subject_key": item.subject_key,
        "payment": item.payment_ref,
        "gateway_order_id": item.gateway_order_id,
        "gateway_payment_id": item.gateway_payment_id,
        "system_amount_paise": item.system_amount_paise,
        "gateway_amount_paise": item.gateway_amount_paise,
        "acknowledgement": ack_dict(effective.get(item.subject_key)),
    }


def summary() -> dict:
    """The overview: per flow its latest run and what is unexplained, the order checks, the shortfalls and the
    close-out state. A fixed number of queries per flow."""
    effective = acknowledgements.effective_map()
    flows = {}
    for flow in FLOWS:
        run = runs.latest_run(flow)
        done = runs.latest_done_run(flow)
        unexplained = 0
        if done is not None:
            keys = set(done.items.values_list("subject_key", flat=True))
            unexplained = sum(1 for key in keys if key not in effective)
        flows[flow] = {
            "latest_run": run_dict(run) if run else None,
            "last_completed_run": done.ref if done else None,
            "unacknowledged": unexplained,
        }
    found = orders.findings()
    by_check: dict[str, dict[str, int]] = {}
    for finding in found:
        row = by_check.setdefault(finding.check, {"findings": 0, "unacknowledged": 0})
        row["findings"] += 1
        row["unacknowledged"] += 0 if finding.subject_key in effective else 1
    entries, coins = shortfalls.total()
    missing = sum(1 for ref in shortfalls.all_refs() if f"SHORTFALL:{ref}" not in effective)
    when = closeout.closed_at()
    return {
        "flows": flows,
        "orders": by_check,
        "shortfalls": {"entries": entries, "coins": coins, "unacknowledged": missing},
        "closeout": {
            "state": "CLOSED" if when else "OPEN",
            "closed_at": iso(when),
            "integrity_ok": closeout.integrity_ok(),
        },
    }
