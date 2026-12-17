# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The close-out engine (FR-ANL-20, SRS 18.6; plan 4.14b B.5; RC-7 to RC-12).

Close-out is an Admin action that FREEZES A SIGNED REPORT. It is not a state of the whole system: gateway
webhooks and late corrections still arrive and are still applied after it, and the screens show the DRIFT
since (RC-10).

* `preview` (the dry run) evaluates every required check in one read-only snapshot and returns the report with
  its digest; the only write is its audit row.
* `close` needs a reason, the typed phrase and the previewed digest. One transaction that starts in
  REPEATABLE READ and takes the singleton FOR UPDATE as its first statement: a close that waited behind another
  one gets SQLSTATE 40001, the retry wrapper runs it again as a fresh transaction, and the second attempt finds
  it already closed (409 ALREADY_CLOSED, never a second event). It recomputes every check on its own snapshot,
  refuses unless all PASS (409 CHECKS_FAILED) and unless the digest matches (409 REPORT_CHANGED), then writes
  the CLOSED event, moves the state, audits and queues the notice to the other Admin(s), all together.
* `reopen` (RC-9) is the only way back to OPEN. Before any purge it writes a REOPENED event; once any personal
  data has been purged it is refused (409 PURGE_STARTED), and the database refuses it too (RC-11).
* `closed_at` and `reconciliation_closed` are the ONLY readers of the singleton state outside this module's
  own screens: 4.15b's purge reads them. `closed_at()` is derived from the EVENT LOG and cross-checked with the
  state row; a forged state row answers None.

The digest is the SHA-256 of the canonical JSON (sorted keys, no whitespace) of the report WITHOUT its
`computed_at`, so a preview and a close of the same facts agree. The report holds refs, codes and counts only:
no name, email or Unique User ID, so the 4.15b purge leaves it intact."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from contextlib import contextmanager
from datetime import datetime

from django.db import connection, transaction

from apps.accounts.models import Account, AccountState, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.db.snapshot import read_snapshot
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import acknowledgements, checks, emails, idempotent, orders, runs, shortfalls, vendors
from .errors import conflict, invalid
from .models import CloseoutEvent, Item
from .types import (
    CLOSE_CONFIRMATION,
    FLOWS,
    REOPEN_CONFIRMATION,
    CheckStatus,
    CloseState,
    EventKind,
)

logger = logging.getLogger(__name__)
SCOPE_CLOSE = "reconciliation-close"
SCOPE_REOPEN = "reconciliation-reopen"
_SHA = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)


# --- the marker 4.15b reads (B.5.5) -------------------------------------------------------------------------


def _read(lock: bool) -> tuple[str, int | None, tuple | None]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT state, current_event_id FROM reconciliation_closeoutstate WHERE id = 1"
            + (" FOR SHARE" if lock else "")
        )
        state, current = cursor.fetchone()
        cursor.execute(
            "SELECT id, kind, created_at FROM reconciliation_closeoutevent ORDER BY seq DESC LIMIT 1"
        )
        return state, current, cursor.fetchone()


def closed_at(*, lock: bool = False) -> datetime | None:
    """The aware UTC instant of the CLOSED event that is current, or None when reconciliation is OPEN.

    Derived from the event log and cross-checked with the state row: the highest-seq event must be a CLOSED one
    and the row must say CLOSED and point at it. If they disagree (a forged row) the answer is None.

    `lock=True` takes FOR SHARE on the singleton row, so a concurrent reopen waits for the caller's transaction
    to end; it must be called inside one (4.15b: at start, resume and each batch under its own run lock)."""
    if lock and not connection.in_atomic_block:
        raise RuntimeError("closed_at(lock=True) must be called inside the caller's transaction.")
    state, current, event = _read(lock)
    if (
        state == CloseState.CLOSED
        and event is not None
        and event[1] == EventKind.CLOSED
        and event[0] == current
    ):
        return event[2]
    return None


def reconciliation_closed(*, lock: bool = False) -> bool:
    return closed_at(lock=lock) is not None


def integrity_ok() -> bool:
    """False when the state row and the event log disagree (shown as a warning; it cannot start the clock)."""
    state, current, event = _read(False)
    if state == CloseState.OPEN:
        return event is None or event[1] == EventKind.REOPENED
    return event is not None and event[1] == EventKind.CLOSED and event[0] == current


# --- the report ---------------------------------------------------------------------------------------------


def _canonical(report: dict) -> str:
    return json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest_of(report: dict) -> str:
    """SHA-256 of the canonical JSON of the report without its `computed_at`."""
    body = {key: value for key, value in report.items() if key != "computed_at"}
    return hashlib.sha256(_canonical(body).encode("ascii")).hexdigest()


def _flows_section() -> dict:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT flow, count(*), coalesce(sum(amount_paise), 0) FROM payments_payment "
            "WHERE state = 'SUCCESS' GROUP BY flow"
        )
        collected = {flow: (count, int(paise)) for flow, count, paise in cursor.fetchall()}
    section = {}
    for flow in FLOWS:
        run = runs.latest_done_run(flow)
        count, paise = collected.get(flow, (0, 0))
        section[flow] = {
            "run": run.ref if run else None,
            "scope": run.scope if run else None,
            "current": runs.is_current(run) if run else False,
            "by_class": (run.counts or {}).get("by_class", {}) if run else {},
            "payments_collected": count,
            "payments_collected_paise": paise,
        }
    return section


def _vendor_facts() -> vendors.VendorFacts | None:
    """None when the vendor read fails: check V-1 reports that as its own FAIL, so the dry run and the drift
    view still answer (and a close is refused)."""
    try:
        with transaction.atomic():
            return vendors.collect()
    except Exception as exc:  # noqa: BLE001  (RC-7a)
        logger.error("The vendor read raised %s.", type(exc).__name__)
        return None


def outstanding() -> list[dict]:
    """Every outstanding discrepancy (the latest run of each flow, the order checks, the shortfalls, the vendor
    divergences) with its effective acknowledgement, or None."""
    effective = acknowledgements.effective_map()
    keys: dict[str, str] = {}
    for flow in FLOWS:
        run = runs.latest_done_run(flow)
        if run is not None:
            for key, klass in Item.objects.filter(run=run).order_by("id").values_list("subject_key", "klass"):
                keys.setdefault(key, klass)
    for finding in orders.findings():
        keys.setdefault(finding.subject_key, finding.check)
    for ref in shortfalls.all_refs():
        keys.setdefault(f"SHORTFALL:{ref}", "SHORTFALL")
    facts = _vendor_facts()
    keys.update(facts.keys if facts else {})
    rows = []
    for key in sorted(keys):
        row = effective.get(key)
        rows.append(
            {
                "subject_key": key,
                "class": keys[key],
                "disposition": row.disposition if row else None,
                "acknowledged_at": row.created_at.isoformat() if row else None,
                "note": int(row.subject_key.partition("#")[2] or 1) if row else 0,
            }
        )
    return rows


def _holds_and_events() -> tuple[dict, dict, dict]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM ledger_hold WHERE state = 'ACTIVE'")
        holds = cursor.fetchone()[0]
        cursor.execute("SELECT state, count(*) FROM events_registerableevent GROUP BY state ORDER BY state")
        event_states = dict(cursor.fetchall())
        cursor.execute("SELECT count(*) FROM events_registerableevent WHERE archived_at IS NOT NULL")
        archived = cursor.fetchone()[0]
    count, coins = shortfalls.total()
    return (
        {"active_holds": holds},
        {"by_state": event_states, "archived": archived},
        {"entries": count, "coins": coins},
    )


def _reversal_waivers() -> list[dict]:
    """Owner decision 13: every rejected SideQuest reversal an Admin waived, so the close shows what was let go.
    References, coins and the time only; the reason is in the audit log."""
    from apps.sidequest.models import ReversalRejectionWaiver

    rows = ReversalRejectionWaiver.objects.order_by("id").values_list(
        "due__ref", "request_ref", "due__entry__ref", "due__entry__balance_effect", "waived_at"
    )
    return [
        {
            "reversal_due": due,
            "reversal_request_ref": request,
            "transaction_id": entry,
            "coins": abs(effect),
            "waived_at": waived_at.isoformat(),
        }
        for due, request, entry, effect, waived_at in rows
    ]


def build_report(results: list[checks.CheckResult] | None = None) -> dict:
    """Evaluate (or take) every check and assemble the report. Call inside one snapshot."""
    results = checks.evaluate_all() if results is None else results
    discrepancies = outstanding()
    facts = _vendor_facts()
    holds, events, shortfall = _holds_and_events()
    integrity = next((r for r in results if r.id == "I-1"), None)
    verify: dict[str, list[str]] = {label: [] for label in (integrity.detail if integrity else {})}
    for line in integrity.refs if integrity else []:
        label, _, text = line.partition(": ")
        verify.setdefault(label, []).append(text)
    circulation = checks.circulation_report() if _circulation_built(results) else None
    if circulation is not None:
        circulation = json.loads(
            json.dumps(circulation, default=str)
        )  # plain JSON, whatever the report holds
    acknowledged = sum(1 for d in discrepancies if d["disposition"])
    return {
        "computed_at": runs._db_now().isoformat(),  # noqa: SLF001
        "checks": [
            {k: v for k, v in r.as_dict().items() if k not in {"title", "note", "acknowledgeable"}}
            for r in results
        ],
        "circulation": circulation,
        "flows": _flows_section(),
        "outstanding": discrepancies,
        "reversal_waivers": _reversal_waivers(),
        "holds": holds,
        "markets": next((r.counts for r in results if r.id == "L-3"), {}),
        "shortfalls": shortfall,
        "vendors": dict(facts.counts) if facts else {},  # refs are in `outstanding`
        "events": events,
        "verify": verify,
        "counts": {
            "checks_total": len(results),
            "checks_passed": sum(1 for r in results if r.status == CheckStatus.PASS),
            "outstanding": len(discrepancies),
            "acknowledged": acknowledged,
        },
    }


def _circulation_built(results: list[checks.CheckResult]) -> bool:
    return any(r.id == "L-1" and r.status != CheckStatus.NOT_BUILT for r in results)


def _status_counts(results: list[checks.CheckResult]) -> dict[str, int]:
    return {status.value: sum(1 for r in results if r.status == status) for status in CheckStatus}


def _answer(report: dict, results: list[checks.CheckResult]) -> dict:
    return {
        "report": report,
        "report_sha256": digest_of(report),
        "checks": [r.as_dict() for r in results],
        "can_close": all(r.status == CheckStatus.PASS for r in results),
    }


# --- the dry run --------------------------------------------------------------------------------------------


def preview(*, actor: Account, correlation_id: uuid.UUID) -> dict:
    """Evaluate everything in one read-only snapshot; the only write is the audit row."""
    with read_snapshot(), vendors.memo():
        results = checks.evaluate_all()
        report = build_report(results)
    answer = _answer(report, results)
    with transaction.atomic():
        audit.record(
            AuditAction.RECONCILIATION_CLOSEOUT_PREVIEWED,
            actor=actor,
            correlation_id=correlation_id,
            target=("reconciliation_closeout", "preview"),
            metadata={"statuses": _status_counts(results), "report_sha256": answer["report_sha256"]},
        )
    return answer


# --- close and reopen ---------------------------------------------------------------------------------------


@contextmanager
def _repeatable_read():
    """A transaction whose FIRST statement is `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ` (read-write).
    Inside a transaction that is already open (a test's wrapper) the level cannot change, so only a savepoint
    is taken; the committed race suite proves the real ordering (T-15)."""
    if connection.in_atomic_block:
        with transaction.atomic():
            yield
        return
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        yield


def _lock_state() -> str:
    """The singleton FOR UPDATE, as the first query: the snapshot is taken here, before any wait."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT state FROM reconciliation_closeoutstate WHERE id = 1 FOR UPDATE")
        return cursor.fetchone()[0]


def _next_seq() -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT coalesce(max(seq), 0) + 1 FROM reconciliation_closeoutevent")
        return cursor.fetchone()[0]


def _move_state(*, state: str, event: CloseoutEvent | None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE reconciliation_closeoutstate SET state = %s, current_event_id = %s, version = version + 1 "
            "WHERE id = 1",
            [state, event.pk if event else None],
        )


def _notify_other_admins(*, actor: Account, action: str, seq: int, correlation_id: uuid.UUID) -> int:
    others = Account.objects.filter(role=Role.ADMIN, state=AccountState.ACTIVE).exclude(pk=actor.pk)
    count = 0
    for admin in others.order_by("pk"):
        queue_email(
            Template.RECONCILIATION_CLOSEOUT_NOTICE,
            account=admin,
            trigger="reconciliation_closeout",
            correlation_id=correlation_id,
            purpose=emails.purpose_for(action, actor.pk, seq),
        )
        count += 1
    return count


def _clean_close(reason: object, confirm: object, sha: object) -> tuple[str, str]:
    from . import validation

    text = validation.reason(reason)
    if confirm != CLOSE_CONFIRMATION:
        raise invalid("confirm", f'Type "{CLOSE_CONFIRMATION}" to confirm.')
    if not isinstance(sha, str) or not _SHA.match(sha):
        raise invalid("report_sha256", "Send the digest of the dry run you reviewed.")
    return text, sha


def close(
    *,
    actor_id: int,
    reason: object,
    confirm: object,
    report_sha256: object,
    key: str,
    correlation_id: uuid.UUID,
) -> tuple[int, dict]:
    text, sha = _clean_close(reason, confirm, report_sha256)
    fields = {"reason": text, "confirm": CLOSE_CONFIRMATION, "report_sha256": sha}
    return retry_on_conflict(lambda: _close_once(actor_id, text, sha, key, fields, correlation_id))


def _close_once(actor_id: int, reason: str, sha: str, key: str, fields: dict, correlation_id: uuid.UUID):
    with _repeatable_read(), vendors.memo():
        state = _lock_state()  # the first query of the transaction
        actor = Account.objects.get(pk=actor_id, role=Role.ADMIN)

        def operation() -> tuple[int, dict]:
            if state == CloseState.CLOSED:
                raise conflict("state", "Reconciliation is already closed.", "ALREADY_CLOSED")
            results = checks.evaluate_all()
            failing = [r for r in results if r.status != CheckStatus.PASS]
            if failing:
                raise conflict(
                    "checks",
                    "Some required checks do not pass.",
                    "CHECKS_FAILED",
                    extra={"checks": [r.as_dict() for r in failing]},
                )
            report = build_report(results)
            if digest_of(report) != sha:
                raise conflict(
                    "report_sha256", "The report changed since the dry run. Run it again.", "REPORT_CHANGED"
                )
            event = CloseoutEvent.objects.create(
                seq=_next_seq(),
                kind=EventKind.CLOSED.value,
                actor=actor,
                reason=reason,
                report=report,
                report_sha256=sha,
                correlation_id=correlation_id,
            )
            _move_state(state=CloseState.CLOSED.value, event=event)
            audit.record(
                AuditAction.RECONCILIATION_CLOSED,
                actor=actor,
                correlation_id=correlation_id,
                target=("reconciliation_closeout", str(event.seq)),
                reason=reason,
                new_status=CloseState.CLOSED.value,
                previous_status=CloseState.OPEN.value,
                metadata={"seq": event.seq, "report_sha256": sha, **report["counts"]},
            )
            _notify_other_admins(actor=actor, action="CLOSED", seq=event.seq, correlation_id=correlation_id)
            return 201, {"ok": True, "event": event_dict(event, actor)}

        return idempotent.within(
            account_id=actor_id,
            scope=SCOPE_CLOSE,
            key=key,
            fields=fields,
            resource_ref="closeout",
            operation=operation,
        )


def reopen(
    *, actor_id: int, reason: object, confirm: object, key: str, correlation_id: uuid.UUID
) -> tuple[int, dict]:
    from . import validation

    text = validation.reason(reason)
    if confirm != REOPEN_CONFIRMATION:
        raise invalid("confirm", f'Type "{REOPEN_CONFIRMATION}" to confirm.')
    fields = {"reason": text, "confirm": REOPEN_CONFIRMATION}
    return retry_on_conflict(lambda: _reopen_once(actor_id, text, key, fields, correlation_id))


def purge_begun() -> bool:
    """Whether any personal data has been purged (RC-9): the database's own function, so the service and the
    trigger can never disagree."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT reconciliation_purge_begun()")
        return bool(cursor.fetchone()[0])


def _reopen_once(actor_id: int, reason: str, key: str, fields: dict, correlation_id: uuid.UUID):
    # B.5.5 (review M-1): READ COMMITTED, so a reopen that waited behind 4.15b's FOR SHARE reads the committed
    # purge state afresh instead of failing with 40001 on a stale snapshot.
    with transaction.atomic():
        state = _lock_state()
        actor = Account.objects.get(pk=actor_id, role=Role.ADMIN)

        def operation() -> tuple[int, dict]:
            if state != CloseState.CLOSED:
                raise conflict("state", "Reconciliation is not closed.", "NOT_CLOSED")
            if purge_begun():
                raise conflict(
                    "state",
                    "Personal data has already been purged, so reconciliation cannot be reopened.",
                    "PURGE_STARTED",
                )
            event = CloseoutEvent.objects.create(
                seq=_next_seq(),
                kind=EventKind.REOPENED.value,
                actor=actor,
                reason=reason,
                correlation_id=correlation_id,
            )
            _move_state(state=CloseState.OPEN.value, event=None)
            audit.record(
                AuditAction.RECONCILIATION_REOPENED,
                actor=actor,
                correlation_id=correlation_id,
                target=("reconciliation_closeout", str(event.seq)),
                reason=reason,
                new_status=CloseState.OPEN.value,
                previous_status=CloseState.CLOSED.value,
                metadata={"seq": event.seq},
            )
            _notify_other_admins(actor=actor, action="REOPENED", seq=event.seq, correlation_id=correlation_id)
            return 201, {"ok": True, "event": event_dict(event, actor)}

        return idempotent.within(
            account_id=actor_id,
            scope=SCOPE_REOPEN,
            key=key,
            fields=fields,
            resource_ref="closeout",
            operation=operation,
        )


# --- reading the state --------------------------------------------------------------------------------------


def event_dict(event: CloseoutEvent, actor: Account | None = None) -> dict:
    actor = actor or event.actor
    return {
        "seq": event.seq,
        "kind": event.kind,
        "actor": actor.full_name,
        "reason": event.reason,
        "report_sha256": event.report_sha256,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


def history() -> list[dict]:
    return [event_dict(e) for e in CloseoutEvent.objects.select_related("actor").order_by("seq")]


def current_report() -> dict | None:
    """The stored report of the CLOSED event that is current, or None."""
    if closed_at() is None:
        return None
    event = CloseoutEvent.objects.order_by("-seq").first()
    return event.report if event is not None and event.kind == EventKind.CLOSED else None


def drift() -> list[dict]:
    """What differs from the stored report now (RC-10): checks that no longer pass, discrepancies that were
    not in the report, and the payments that changed since. Read only; it never reopens anything and never
    changes `closed_at()`."""
    stored = current_report()
    if stored is None:
        return []
    when = closed_at()
    items: list[dict] = []
    with read_snapshot(), vendors.memo():
        results = checks.evaluate_all()
        before = {c["id"]: c["status"] for c in stored.get("checks", [])}
        items.extend(
            {
                "kind": "CHECK",
                "id": r.id,
                "was": before.get(r.id),
                "now": r.status.value,
                "acknowledged": False,
            }
            for r in results
            if before.get(r.id) == CheckStatus.PASS and r.status != CheckStatus.PASS
        )
        known = {d["subject_key"] for d in stored.get("outstanding", [])}
        items.extend(
            {
                "kind": "DISCREPANCY",
                "id": d["subject_key"],
                "class": d["class"],
                "acknowledged": d["disposition"] is not None,
            }
            for d in outstanding()
            if d["subject_key"] not in known
        )
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM payments_payment WHERE state_changed_at > %s", [when])
            changed = cursor.fetchone()[0]
        if changed:
            items.append(
                {"kind": "PAYMENTS_CHANGED", "id": "payments", "count": changed, "acknowledged": False}
            )
    return items
