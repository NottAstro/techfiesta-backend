# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The close-out check registry (RC-7, RC-7a; FR-ANL-20, SRS 18.6).

The list is FIXED in code. Every check ends as exactly one of PASS, FAIL, NOT_BUILT or STALE, and only PASS
lets the close go ahead:
* a check whose source module is not built or not importable answers NOT_BUILT, which BLOCKS (there is no
  "when installed" skip: an absent module can never be a pass by omission);
* a check that raises while it is evaluated is FAIL, never PASS (RC-7a);
* L-1 (circulation) and I-1 (integrity) read no acknowledgement: they are the system's own correctness, so an
  imbalance or a `*_verify` problem can never be explained away (FR-ANL-13). Every other discrepancy may be
  explained by an immutable, audited acknowledgement (B-7).

`evaluate_all()` runs every check in the caller's snapshot (a read-only snapshot for the dry run, the close's
own REPEATABLE READ transaction for the close), so one report is one instant.

E-1 (events), S-1 (flagged attempts), V-1 (vendor reconciliation) and X-1 (coin expiry) are 4.14b2's; only
V-1 of the four accepts acknowledgements."""

from __future__ import annotations

import importlib
import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from django.apps import apps as django_apps
from django.db import connection, transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from apps.festival.models import PlatformSettings

from . import acknowledgements, orders, runs, shortfalls, vendors
from .types import (
    FLOWS,
    OPEN_RECEIPT_MINUTES,
    VERIFY_MODULES,
    VERIFY_OPTIONS,
    CheckStatus,
    RunState,
    Scope,
)

logger = logging.getLogger(__name__)
MAX_REFS = 20


class NotBuilt(Exception):  # noqa: N818  (a verdict, not an error)
    """The check's source module is not built yet."""

    def __init__(self, source: str) -> None:
        super().__init__(source)
        self.source = source


@dataclass
class CheckResult:
    id: str
    title: str
    status: CheckStatus
    code: str = ""
    note: str = ""
    counts: dict[str, int] = field(default_factory=dict)
    refs: list[str] = field(default_factory=list)
    detail: dict[str, str] = field(default_factory=dict)
    acknowledgeable: bool = True
    sub_slice: str = "b1"

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status.value,
            "code": self.code,
            "note": self.note,
            "counts": dict(self.counts),
            "refs": list(self.refs[:MAX_REFS]),
            "detail": dict(self.detail),
            "acknowledgeable": self.acknowledgeable,
            "sub_slice": self.sub_slice,
        }


def _pass(note: str = "", **counts: int) -> CheckResult:
    return CheckResult("", "", CheckStatus.PASS, note=note, counts=counts)


def _fail(code: str, note: str, refs=(), **counts: int) -> CheckResult:
    return CheckResult("", "", CheckStatus.FAIL, code=code, note=note, counts=counts, refs=list(refs))


# --- F-1 ----------------------------------------------------------------------------------------------------


def _festival_over() -> CheckResult:
    end = PlatformSettings.objects.only("festival_end_date").get().festival_end_date
    if end is None:
        return _fail("FESTIVAL_END_NOT_SET", "The festival end date is not set.")
    if timezone.localdate() <= end:
        return _fail("FESTIVAL_NOT_OVER", "The festival has not ended yet.")
    return _pass("The festival has ended.")


# --- P-1, P-2, P-3 ------------------------------------------------------------------------------------------


def _gateway_runs() -> CheckResult:
    detail: dict[str, str] = {}
    for flow in FLOWS:
        run = runs.latest_run(flow)
        if run is None:
            detail[flow] = "NO_RUN"
        elif run.state in (RunState.QUEUED, RunState.RUNNING):
            detail[flow] = "RUN_IN_PROGRESS"
        elif run.state == RunState.FAILED:
            detail[flow] = "RUN_FAILED"
        elif run.scope != Scope.FULL:
            detail[flow] = "NOT_FULL"
        elif (run.counts or {}).get("refetch_capped"):
            detail[flow] = "REFETCH_CAPPED"
        elif not runs.is_current(run):
            detail[flow] = "CHANGED_SINCE_RUN"
        else:
            detail[flow] = "PASS"
    bad = {flow: code for flow, code in detail.items() if code != "PASS"}
    result = CheckResult("", "", CheckStatus.PASS, detail=detail)
    if not bad:
        result.note = "Every flow has a current full run with no cap."
    elif set(bad.values()) == {"CHANGED_SINCE_RUN"}:
        result.status, result.code = CheckStatus.STALE, "CHANGED_SINCE_RUN"
        result.note = "A payment changed after the last run. Run reconciliation again."
    else:
        result.status = CheckStatus.FAIL
        result.code = sorted(set(bad.values()) - {"CHANGED_SINCE_RUN"})[0]
        result.note = "Each flow needs a completed, current, full run that was not capped."
    return result


def _gateway_discrepancies() -> CheckResult:
    acknowledged = acknowledgements.acknowledged_bases()
    total = unexplained = 0
    refs: list[str] = []
    detail: dict[str, str] = {}
    stale = False
    for flow in FLOWS:
        run = runs.latest_done_run(flow)
        if run is None:
            detail[flow] = "NO_RUN"
            continue
        keys = list(run.items.order_by("id").values_list("subject_key", flat=True))
        missing = [key for key in dict.fromkeys(keys) if key not in acknowledged]
        total += len(keys)
        unexplained += len(missing)
        refs.extend(missing)
        detail[flow] = "PASS" if not missing else "UNEXPLAINED"
        if not runs.is_current(run):
            stale = True
    if "NO_RUN" in detail.values():
        result = _fail(
            "NO_RUN", "A flow has no completed run.", refs, items=total, unacknowledged=unexplained
        )
    elif unexplained:
        result = _fail(
            "UNEXPLAINED", "Some gateway discrepancies are not explained.", refs, items=total,
            unacknowledged=unexplained,
        )  # fmt: skip
    elif stale:
        result = CheckResult("", "", CheckStatus.STALE, code="CHANGED_SINCE_RUN", counts={"items": total})
        result.note = "A payment changed after the last run. Run reconciliation again."
    else:
        result = _pass("Every gateway discrepancy is resolved or explained.", items=total, unacknowledged=0)
    result.detail = detail
    return result


def _open_payments() -> CheckResult:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ref FROM payments_payment WHERE state IN ('INITIATED', 'PENDING') ORDER BY id LIMIT %s",
            [MAX_REFS],
        )
        refs = [row[0] for row in cursor.fetchall()]
        cursor.execute("SELECT count(*) FROM payments_payment WHERE state IN ('INITIATED', 'PENDING')")
        open_count = cursor.fetchone()[0]
        cursor.execute(
            "SELECT count(*) FROM payments_webhookreceipt WHERE outcome = 'RECEIVED' "
            "AND received_at < statement_timestamp() - make_interval(mins => %s)",
            [OPEN_RECEIPT_MINUTES],
        )
        unprocessed = cursor.fetchone()[0]
    if open_count or unprocessed:
        return _fail(
            "OPEN_PAYMENTS", "A payment is still open, or a webhook is unprocessed.", refs,
            open_payments=open_count, unprocessed_receipts=unprocessed,
        )  # fmt: skip
    return _pass("No payment is open.", open_payments=0, unprocessed_receipts=0)


# --- O-1 ----------------------------------------------------------------------------------------------------


def _order_discrepancies() -> CheckResult:
    acknowledged = acknowledgements.acknowledged_bases()
    found = orders.findings()
    missing = [f.subject_key for f in found if f.subject_key not in acknowledged]
    awaiting, awaiting_refs = orders.awaiting_payment_refs(MAX_REFS)
    counts = {"findings": len(found), "unacknowledged": len(missing), "awaiting_payment": awaiting}
    if missing or awaiting:
        return CheckResult(
            "", "", CheckStatus.FAIL, code="ORDERS", counts=counts, refs=missing + awaiting_refs,
            note="An order discrepancy is not explained, or an order is still awaiting payment.",
        )  # fmt: skip
    return _pass("No order discrepancy is outstanding.", **counts)


# --- L-1 ----------------------------------------------------------------------------------------------------


def circulation_report() -> dict | None:
    """The 4.14a1 circulation report as a plain dict, or None when that module is not built (NOT_BUILT)."""
    try:
        module = importlib.import_module("apps.analytics.reports.circulation")
    except ImportError:
        return None
    result = module.compute()
    if isinstance(result, dict):
        return dict(result)
    return {"balanced": bool(getattr(result, "balanced", False))}


def _circulation() -> CheckResult:
    report = circulation_report()
    if report is None:
        raise NotBuilt("4.14a1 (the circulation report)")
    if report.get("balanced") is not True:
        return _fail("IMBALANCE", "The coin circulation does not balance. This is a defect: fix it first.")
    return _pass("The coin circulation balances.")


# --- L-2 to L-5 ---------------------------------------------------------------------------------------------


def _holds() -> CheckResult:
    with connection.cursor() as cursor:
        cursor.execute("SELECT kind, count(*) FROM ledger_hold WHERE state = 'ACTIVE' GROUP BY kind")
        by_kind = dict(cursor.fetchall())
    if by_kind:
        return _fail("ACTIVE_HOLDS", "Holds are still active.", **{k.lower(): v for k, v in by_kind.items()})
    return _pass("Every hold is in a terminal state.", prediction=0, redemption=0)


def _markets() -> CheckResult:
    from apps.predictions import selectors

    open_markets = selectors.unresolved_markets()
    if open_markets:
        return _fail(
            "UNRESOLVED_MARKETS", "A prediction market is not settled or voided.",
            [m["market"] for m in open_markets], markets=len(open_markets),
        )  # fmt: skip
    return _pass("Every prediction market is settled or voided.", markets=0)


def _corrections() -> CheckResult:
    from apps.ledger.models import AdjustmentRequest, LedgerEntry, ReversalRequest
    from apps.ledger.types import EntryType
    from apps.sidequest.models import ReversalDue

    refs = [
        *AdjustmentRequest.objects.filter(state="PENDING_APPROVAL")
        .order_by("id")
        .values_list("ref", flat=True),
        *ReversalRequest.objects.filter(state="PENDING_APPROVAL")
        .order_by("id")
        .values_list("ref", flat=True),
    ]
    # A disqualified reward whose reversal was never filed or waived is a coin correction still owed.
    reversed_already = LedgerEntry.objects.filter(
        type__in=(EntryType.REVERSAL.value,), reverses_id=OuterRef("entry_id")
    )
    unfiled = list(
        ReversalDue.objects.filter(reversal_request_ref="", waived_at__isnull=True)
        .exclude(Exists(reversed_already))
        .order_by("id")
        .values_list("ref", flat=True)
    )
    counts = {"pending": len(refs), "unfiled_reversals": len(unfiled)}
    if refs or unfiled:
        return _fail(
            "PENDING_CORRECTIONS",
            "A coin correction is waiting for approval, or a SideQuest reversal is not filed or waived.",
            refs + unfiled,
            **counts,
        )
    return _pass("No coin correction is waiting.", **counts)


def _shortfalls() -> CheckResult:
    acknowledged = acknowledgements.acknowledged_bases()
    keys = [f"SHORTFALL:{ref}" for ref in shortfalls.all_refs()]
    missing = [key for key in keys if key not in acknowledged]
    entries, coins = shortfalls.total()
    counts = {"entries": entries, "unacknowledged": len(missing), "coins": coins}
    if missing:
        return _fail("UNEXPLAINED_SHORTFALLS", "A shortfall is not explained.", missing, **counts)
    return _pass("Every shortfall is explained.", **counts)


# --- I-1 ----------------------------------------------------------------------------------------------------


def _integrity() -> CheckResult:
    detail: dict[str, str] = {}
    refs: list[str] = []
    problems = 0
    for name in VERIFY_MODULES:
        label = name.split(".")[1]
        try:
            module = importlib.import_module(name)
            found = module.problems(**VERIFY_OPTIONS.get(name, {}))
        except ImportError:
            detail[label] = "NOT_BUILT"
            continue
        except Exception as exc:  # noqa: BLE001  (RC-7a: a verify that raises is a failure)
            logger.error("Integrity module %s raised %s.", name, type(exc).__name__)
            detail[label] = "FAIL"
            problems += 1
            refs.append(f"{label}: could not be run")
            continue
        detail[label] = "FAIL" if found else "PASS"
        problems += len(found)
        refs.extend(f"{label}: {line}" for line in found[:MAX_REFS])
    result = CheckResult("", "", CheckStatus.PASS, detail=detail, counts={"modules": len(VERIFY_MODULES)})
    result.counts["problems"] = problems
    result.refs = refs
    if "FAIL" in detail.values():
        result.status, result.code = CheckStatus.FAIL, "INTEGRITY_PROBLEMS"
        result.note = "An integrity check found a problem. This is a defect: fix it first."
    elif "NOT_BUILT" in detail.values():
        result.status, result.code = CheckStatus.NOT_BUILT, "MODULE_MISSING"
        result.note = "An integrity module is not built, so integrity cannot be proven."
    else:
        result.note = "Every integrity check is clean."
    return result


# --- A-1, T-1 -----------------------------------------------------------------------------------------------


def _accommodation() -> CheckResult:
    from apps.accommodation.models import Application

    rows = list(
        # 4.13d: an application with no amount holds no money, so only historic charged rows can be open
        Application.objects.filter(state__in=["SUBMITTED", "PAID"], total_paise__isnull=False)
        .order_by("id")
        .values_list("ref", flat=True)
    )
    if rows:
        return _fail(
            "OPEN_APPLICATIONS", "An accommodation application is not yet resolved.", rows, open=len(rows)
        )
    return _pass("Accommodation money is closed.", open=0)


def _topups() -> CheckResult:
    if not django_apps.is_installed("apps.topups"):
        raise NotBuilt("4.11a (top-ups)")
    try:
        model = importlib.import_module("apps.topups.models").TopUp
    except ImportError:
        raise NotBuilt("4.11a (top-ups)") from None
    rows = list(model.objects.filter(state="AWAITING_PAYMENT").order_by("id").values_list("ref", flat=True))
    if rows:
        return _fail("OPEN_TOPUPS", "A top-up is awaiting payment.", rows, open=len(rows))
    return _pass("No top-up is awaiting payment.", open=0)


# --- E-1, S-1, V-1, X-1 (4.14b2) ----------------------------------------------------------------------------


def _events_settled() -> CheckResult:
    """SETTLED, or cancelled with the cascade finished, or archived with no registration ever (ED-10)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.ref, CASE WHEN e.cancelled_at IS NOT NULL THEN 'cancellation_unfinished' "
            "ELSE lower(e.state) END FROM events_registerableevent e WHERE NOT ("
            "e.state = 'SETTLED' "
            "OR (e.cancelled_at IS NOT NULL AND e.cancellation_completed_at IS NOT NULL) "
            "OR (e.archived_at IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM registrations_registration r WHERE r.event_id = e.id))) ORDER BY e.id"
        )
        rows = cursor.fetchall()
    if rows:
        by_state = Counter(state for _, state in rows)
        return _fail(
            "UNSETTLED_EVENTS", "An event is not settled, cancelled or unused and archived.",
            [ref for ref, _ in rows[:MAX_REFS]], unsettled=len(rows), **by_state,
        )  # fmt: skip
    return _pass("Every event is settled, cancelled or unused and archived.", unsettled=0)


def _flags_resolved() -> CheckResult:
    from apps.sidequest.models import ProctorFlag

    open_flags = ProctorFlag.objects.filter(resolution__isnull=True)
    count = open_flags.count()
    if count:
        refs = list(open_flags.order_by("id").values_list("ref", flat=True)[:MAX_REFS])
        return _fail("OPEN_FLAGS", "A flagged attempt is not resolved.", refs, open_flags=count)
    return _pass("Every flag is resolved.", open_flags=0)


def _vendor_reconciliation() -> CheckResult:
    facts = vendors.collect()
    acknowledged = acknowledgements.acknowledged_bases()
    missing = [key for key in facts.keys if key not in acknowledged]
    counts = {
        "divergent_rows": facts.counts["divergent_rows"],
        "unattributed_debits": facts.counts["unattributed_debits"],
        "unacknowledged": len(missing),
    }
    if missing:
        return _fail("UNEXPLAINED_DIVERGENCE", "A vendor divergence is not explained.", missing, **counts)
    return _pass("Every vendor divergence is explained.", **counts)


def _coin_expiry() -> CheckResult:
    from apps.ledger import clock, expiry
    from apps.ledger.models import ExpiryRun

    running = list(
        ExpiryRun.objects.filter(state=expiry.RUNNING).order_by("id").values_list("ref", flat=True)
    )
    if running:  # first: a cohort run can be moving coins with no global expiry time set
        return _fail("SWEEP_RUNNING", "An expiry run is still running.", running, running=len(running))
    at = PlatformSettings.objects.only("coin_expiry_at").get().coin_expiry_at
    if at is None:
        return _pass("No coin expiry is set.")
    if clock.posting_instant() < at:
        return _fail("EXPIRY_NOT_REACHED", "The coin expiry time has not passed yet.")
    if not ExpiryRun.objects.filter(kind=expiry.GLOBAL, expiry_at=at, state=expiry.DONE).exists():
        return _fail("SWEEP_NOT_DONE", "The expiry sweep for the configured time has not completed.")
    return _pass("The expiry sweep has completed.")


# (id, title, function, acknowledgeable, sub-slice): the fixed list, in the report's order.
REGISTRY: tuple[tuple[str, str, Callable[[], CheckResult], bool, str], ...] = (
    ("F-1", "Festival over", _festival_over, False, "b1"),
    ("P-1", "Each flow reconciled against the gateway", _gateway_runs, False, "b1"),
    ("P-2", "Every gateway discrepancy resolved or explained", _gateway_discrepancies, True, "b1"),
    ("P-3", "No open payment", _open_payments, False, "b1"),
    ("O-1", "Order discrepancies explained", _order_discrepancies, True, "b1"),
    ("L-1", "Coin circulation balances", _circulation, False, "b1"),
    ("L-2", "Every hold is in a terminal state", _holds, False, "b1"),
    ("L-3", "No unresolved prediction market", _markets, False, "b1"),
    ("L-4", "No pending coin correction", _corrections, False, "b1"),
    ("L-5", "Every shortfall explained", _shortfalls, True, "b1"),
    ("I-1", "Integrity checks are clean", _integrity, False, "b1"),
    ("A-1", "Accommodation money closed", _accommodation, False, "b1"),
    ("E-1", "Every event settled", _events_settled, False, "b2"),
    ("S-1", "Flagged attempts resolved", _flags_resolved, False, "b2"),
    ("V-1", "Vendor reconciliation", _vendor_reconciliation, True, "b2"),
    ("X-1", "Coin expiry settled", _coin_expiry, False, "b2"),
    ("T-1", "Top-ups closed", _topups, False, "b1"),
)
IDS = tuple(entry[0] for entry in REGISTRY)


def evaluate(check_id: str) -> CheckResult:
    for ident, title, function, acknowledgeable, sub_slice in REGISTRY:
        if ident == check_id:
            return _run(ident, title, function, acknowledgeable, sub_slice)
    raise KeyError(check_id)


def _run(ident: str, title: str, function: Callable[[], CheckResult], acknowledgeable: bool, sub_slice: str):
    try:
        with transaction.atomic():  # a database error rolls back to here, so the next check still runs
            result = function()
    except NotBuilt as missing:
        result = CheckResult(
            "", "", CheckStatus.NOT_BUILT, code="NOT_BUILT", note=f"Not built yet: {missing.source}."
        )
    except Exception as exc:  # noqa: BLE001  (RC-7a: a check that raises is a FAIL, never a PASS)
        logger.error("Close-out check %s raised %s.", ident, type(exc).__name__)
        result = CheckResult(
            "", "", CheckStatus.FAIL, code="CHECK_RAISED", note="The check could not be run."
        )
    result.id, result.title, result.sub_slice = ident, title, sub_slice
    result.acknowledgeable = acknowledgeable
    return result


def evaluate_all() -> list[CheckResult]:
    return [_run(*entry) for entry in REGISTRY]
