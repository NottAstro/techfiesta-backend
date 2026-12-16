"""Reads and payloads for the result routes (slice 4.8b). No payload carries a participant's name, SAP ID or
Unique User ID; only the unmatched queue shows an external handle, which a manager needs to bind a row."""

from __future__ import annotations

from django.db.models import Q

from apps.accounts.models import Account

from . import clock, scope
from .models import Attempt, AttemptState, LabSession, ResultFile, ResultRow, RowOutcome

MAX_FILES = 50
MAX_UNMATCHED = 200
MAX_OPEN_ATTEMPTS = 100
LIMITATION_NOTICE = (
    "Because results are produced by external software and arrive as a file, the platform cannot "
    "cryptographically verify that the file was not altered between the external platform and upload."
)  # FR-SQ-34: the SRS sentence, shown with every report


def row_payload(row: ResultRow, *, with_handle: bool = False) -> dict:
    body = {
        "id": row.pk,
        "row_number": row.row_number,
        "outcome": row.outcome,
        "check_failed": row.check_failed,
        "message": row.message,
        "attempt_ref": row.attempt.ref if row.attempt_id else None,
        "bound": row.bound_at is not None,
    }
    if with_handle:
        body.update(
            {
                "handle": row.handle,
                "attempt_number": row.attempt_number,
                "tier": row.tier_code,
                "accuracy": str(row.accuracy) if row.accuracy is not None else None,
                "time_taken_ms": row.time_taken_ms,
            }
        )
    return body


def file_payload(rf: ResultFile, *, counts: dict[str, int] | None = None, session_ref: str = "") -> dict:
    body = {
        "ref": rf.ref,
        "session_ref": session_ref or rf.session.ref,
        "source_kind": rf.source_kind,
        "uploaded_at": rf.uploaded_at.isoformat(),
        "original_filename_display": rf.original_filename_display,
        "row_count": rf.row_count,
        "raw_retained": rf.raw_retained,
    }
    if counts is not None:
        body["counts"] = counts
    return body


def report_payload(report) -> dict:
    return {
        "result_file": file_payload(report.result_file, counts=report.counts, session_ref=report.session_ref),
        "replayed": report.replayed,
        "rows": [row_payload(r) for r in report.rows],
        "limitation_notice": LIMITATION_NOTICE,
    }


def visible_files(actor: Account) -> list[ResultFile]:
    now = clock.instant()
    found = []
    for rf in ResultFile.objects.select_related("session__activity__event").order_by("-id")[:200]:
        if scope.may_view_results(actor, rf.session.activity.event, now=now):
            found.append(rf)
        if len(found) >= MAX_FILES:
            break
    return found


def counts_for(result_file_id: int) -> dict[str, int]:
    from django.db.models import Count

    counts = {outcome.value: 0 for outcome in RowOutcome}
    for row in (
        ResultRow.objects.filter(result_file_id=result_file_id).values("outcome").annotate(n=Count("id"))
    ):
        counts[row["outcome"]] = row["n"]
    return counts


def open_attempts(session: LabSession) -> list[dict]:
    """The session's attempts (and sessionless retrospective ones of the same activity and day) that can
    still take a result: refs and numbers, never a name."""
    rows = (
        Attempt.objects.filter(
            Q(session_id=session.pk)
            | Q(
                session__isnull=True,
                is_retrospective=True,
                activity_id=session.activity_id,
                festival_day=session.day_id,
            ),
            state__in=[AttemptState.STARTED, AttemptState.RESULT_PENDING],
            result_row__isnull=True,
        )
        .select_related("tier", "terminal_assigned")
        .order_by("id")[:MAX_OPEN_ATTEMPTS]
    )
    return [
        {
            "ref": a.ref,
            "attempt_number": a.attempt_number_for_day,
            "tier": a.tier.code,
            "terminal": a.terminal_assigned.code if a.terminal_assigned_id else None,
            "state": a.state,
            "started_at": a.started_at.isoformat(),
        }
        for a in rows
    ]
