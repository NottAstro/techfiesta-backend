"""The result import (slice 4.8b; plan B.3; FR-SQ-28 to 38, 51c, 52; ED-15, ED-16; SB-1 to SB-10).

`run(source, ...)` is the one entry. The source is replaceable (FR-SQ-3c): everything after it is the same.

Transactions and lock order (plan B.3, one per row): the file and then each row are their own `transaction
.atomic()`, so a bad row never rolls back a good one (FR-SQ-32) and no transaction holds several attempts.
Each takes the merged order of `locks.py`:
  G0 the shared day lock | G1 the operator (and, for a matched row, the candidate's participant) together,
  ascending | G9 the Coordinator's assignment row | G12 the `ConfigCounter`, the session, the participant's
  limit lock, then the attempt `FOR NO KEY UPDATE`.
The authority of the operator, and the match and every check, are RE-RUN on the locked rows, so a state change
between the plain read and the lock changes the outcome and never corrupts it. The instant is read after the
locks. `ResultFile` is decided by `UNIQUE (session, sha256)` (a loser replays the winner); `ResultRow` by
`UNIQUE (result_file, row_number)` (a re-run skips finished rows and completes the rest). No coin moves, so
`engine.lock` is not used.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.accounts.passwords import participant_of
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import locks as event_locks
from apps.events.scope import is_assigned, is_assigned_under_share_lock, lock_actor
from apps.festival.service import current_settings
from apps.files import service as files
from apps.idempotency import records

from . import attempts as attempt_service
from . import clock, errors, limits, parsing, refs, routing, scope
from . import locks as sq_locks
from .models import (
    Attempt,
    AttemptState,
    LabSession,
    QuestType,
    ResultFile,
    ResultRow,
    RowOutcome,
    SideQuestSettings,
)
from .sources import RawRow, ResultSource, SourceRead
from .tier_terms import tier_as_attempted
from .xlsx_reader import XlsxRefused

IDEMPOTENCY_SCOPE = "sidequest-result-import"
OPEN_STATES = (AttemptState.STARTED, AttemptState.RESULT_PENDING, AttemptState.FLAGGED)
NO_MATCH = "NO_MATCH"
AMBIGUOUS_HANDLE = "AMBIGUOUS_HANDLE"
IDENTITY_NOT_FOUND = "IDENTITY_NOT_FOUND"
MIN_UNCOMPRESSED = 10 * 1024 * 1024  # plan B.5: five times the 2 MB default cap
MAX_UNCOMPRESSED = 64 * 1024 * 1024  # whatever a Manager sets the byte cap to, memory per import is bounded
DISPLAY_NAME_MAX = 120

ROW_MESSAGES = {
    NO_MATCH: "No open attempt of this session has this external handle.",
    AMBIGUOUS_HANDLE: "More than one open attempt has this handle: bind this row by hand.",
    IDENTITY_NOT_FOUND: "An identifier in this row names no participant.",
    parsing.INCOMPLETE: "A required value is missing.",
    parsing.IMPLAUSIBLE: "A value is not plausible.",
    parsing.CONTROL: "A value contains control characters.",
    "ATTEMPT_HAS_RESULT": "This attempt already has a result.",
}


@dataclass
class ImportReport:
    result_file: ResultFile
    replayed: bool
    rows: list[ResultRow]
    counts: dict[str, int] = field(default_factory=dict)
    session_ref: str = ""


def uncompressed_budget(cap_bytes: int) -> int:
    """Five times the upload cap, never below 10 MB and never above 64 MB."""
    return max(MIN_UNCOMPRESSED, min(5 * cap_bytes, MAX_UNCOMPRESSED))


def clean_display_name(raw: str | None) -> str:
    """A display-only version of the client's file name: printable characters, no path, at most 120 (it is
    never used for storage)."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in "<>\"'`")
    return name.strip()[:DISPLAY_NAME_MAX]


def digest_of(stream) -> tuple[int, str]:
    stream.seek(0)
    sha = hashlib.sha256()
    size = 0
    while chunk := stream.read(64 * 1024):
        sha.update(chunk)
        size += len(chunk)
    stream.seek(0)
    return size, sha.hexdigest()


def _audit_permission(me: Account, *, proctor: bool) -> str:
    if me.role in scope.DIRECT_ROLES:
        return ""
    return "PROCTOR" if proctor else "EVENT_ASSIGNMENT"


def _holds_proctor(me: Account, context, now) -> bool:
    from apps.access import selectors as access_selectors

    return access_selectors.has_permission(me, "PROCTOR", context=context, now=now)


def run(
    source: ResultSource,
    *,
    session_ref: str,
    actor_id: int,
    idempotency_key: str,
    display_name: str = "",
    correlation_id: uuid.UUID,
    source_address=None,
) -> ImportReport:
    pre = LabSession.objects.select_related("activity__event").filter(ref=session_ref).first()
    if pre is None:
        raise errors.not_found("There is no such lab session.")
    event = pre.activity.event
    settings = SideQuestSettings.objects.get(pk=1)
    # A plain (lock-free) authority check BEFORE the file is read: a refusal costs nothing. The decision that
    # counts is made again under locks in `_store_file` and in every row.
    me0 = current_actor(actor_id, roles=scope.OPERATOR_ROLES)
    scope.require_uploader(
        me0,
        pre,
        event=event,
        assigned=me0.role == Role.EVENT_COORDINATOR and is_assigned(me0.pk, event.pk),
        now=clock.instant(),
        window_minutes=settings.result_upload_window_minutes,
    )
    size, sha256 = digest_of(source.raw())
    if size > settings.result_file_max_bytes:
        _audit_refused(pre, actor_id, "FILE_TOO_LARGE", size, sha256, correlation_id, source_address)
        raise errors.file_too_large(settings.result_file_max_bytes)
    try:
        read = source.read(
            max_rows=settings.result_file_max_rows,
            max_uncompressed=uncompressed_budget(settings.result_file_max_bytes),
        )
    except XlsxRefused as refused:
        _audit_refused(pre, actor_id, refused.code, size, sha256, correlation_id, source_address)
        raise (
            errors.sheet_too_large(refused.code)
            if refused.code == "FILE_TOO_LARGE"
            else errors.file_refused(refused.code)
        ) from None

    request_digest = records.request_hash({"session": session_ref, "sha256": sha256})
    result_file, replayed, problem = _store_file(
        source,
        pre=pre,
        read=read,
        size=size,
        sha256=sha256,
        actor_id=actor_id,
        idempotency_key=idempotency_key,
        request_digest=request_digest,
        display_name=clean_display_name(display_name),
        correlation_id=correlation_id,
        source_address=source_address,
    )
    if problem is not None:
        raise problem  # a valid workbook missing a column: refused, naming it, and KEPT as a file record

    done = set(ResultRow.objects.filter(result_file_id=result_file.pk).values_list("row_number", flat=True))
    processed = 0
    start = current_settings().festival_start_date
    for raw in read.rows:
        if raw.row_number in done:
            continue
        _apply_row(
            raw,
            read=read,
            result_file_id=result_file.pk,
            session_id=pre.pk,
            actor_id=actor_id,
            festival_start=start,
            correlation_id=correlation_id,
            source_address=source_address,
        )
        processed += 1
    report = build_report(result_file, replayed=replayed)
    if processed:
        _audit_processed(result_file, pre, actor_id, report.counts, correlation_id, source_address)
    return report


def build_report(result_file: ResultFile, *, replayed: bool) -> ImportReport:
    rows = list(
        ResultRow.objects.filter(result_file_id=result_file.pk)
        .select_related("attempt")
        .order_by("row_number")
    )
    counts = {outcome.value: 0 for outcome in RowOutcome}
    for row in rows:
        counts[row.outcome] += 1
    return ImportReport(result_file, replayed, rows, counts, result_file.session.ref)


# --- the file (Tx-F) --------------------------------------------------------------------------------------


def _audit_refused(
    pre: LabSession, actor_id: int, code: str, size: int, sha256: str, correlation_id, address
):
    """A refused file is not kept; it is still traceable by reason, size and hash (no content)."""
    with transaction.atomic():
        me = lock_actor(actor_id, roles=scope.OPERATOR_ROLES)
        audit.record(
            AuditAction.SIDEQUEST_RESULTS_FILE_REFUSED,
            actor=me,
            correlation_id=correlation_id,
            source_address=address,
            event_ref=pre.activity.event.ref,
            target=("lab_session", pre.ref),
            metadata={"reason_code": code, "size_bytes": size, "sha256": sha256, "session_ref": pre.ref},
        )


def _store_file(
    source: ResultSource,
    *,
    pre: LabSession,
    read: SourceRead,
    size: int,
    sha256: str,
    actor_id: int,
    idempotency_key: str,
    request_digest: str,
    display_name: str,
    correlation_id,
    source_address,
) -> tuple[ResultFile, bool, errors.ApiError | None]:
    created: list[str] = []  # bytes written by this call that no committed row owns (yet)
    try:
        result, replayed, problem = _store_file_tx(
            source,
            pre=pre,
            read=read,
            size=size,
            sha256=sha256,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            request_digest=request_digest,
            display_name=display_name,
            correlation_id=correlation_id,
            source_address=source_address,
            created=created,
        )
    except BaseException:
        if created:
            files.discard(created[0])  # the transaction did not commit: no row will own these bytes
        raise
    return result, replayed, problem


def _store_file_tx(
    source: ResultSource,
    *,
    pre: LabSession,
    read: SourceRead,
    size: int,
    sha256: str,
    actor_id: int,
    idempotency_key: str,
    request_digest: str,
    display_name: str,
    correlation_id,
    source_address,
    created: list[str],
) -> tuple[ResultFile, bool, errors.ApiError | None]:
    event = pre.activity.event
    problem: errors.ApiError | None = None
    with transaction.atomic():
        sq_locks.day_lock(pre.day_id, shared=True)  # G0
        me = lock_actor(actor_id, roles=scope.OPERATOR_ROLES)  # G1
        assigned = me.role == Role.EVENT_COORDINATOR and is_assigned_under_share_lock(me.pk, event.pk)  # G9
        session = sq_locks.lock_session(pre.pk, sq_locks.SHARE)  # G12
        now = clock.instant()  # after every lock
        window = SideQuestSettings.objects.get(pk=1).result_upload_window_minutes
        context = scope.require_uploader(
            me, session, event=event, assigned=assigned, now=now, window_minutes=window
        )  # re-checked under the locks: a revoked Proctor stops here
        # LB-09: imports for existing open attempts remain allowed after day settlement (late results are
        # reviewed and paid QUEST_REWARD without changing settled standings); G0 shared lock serialises them.
        earlier = records.lookup(account_id=me.pk, scope=IDEMPOTENCY_SCOPE, key=idempotency_key)
        if earlier is not None and earlier.request_hash != request_digest:
            raise errors.conflict(
                "idempotency_key", "This Idempotency-Key was already used for a different request."
            )
        existing = (
            ResultFile.objects.filter(ref=earlier.resource_ref).first()
            if earlier is not None
            else ResultFile.objects.filter(session_id=session.pk, sha256=sha256).first()
        )
        replayed = existing is not None
        if existing is None:
            try:
                with transaction.atomic():  # a savepoint: the loser of a race rolls back its StoredFile too
                    stored = files.store(
                        "SQ_RESULT", source.raw(), detected_type=source.detected_type, owner=me
                    )
                    created.append(stored.storage_name)
                    existing = ResultFile.objects.create(
                        ref=_new_ref(),
                        stored_file=stored,
                        sha256=sha256,
                        session=session,
                        source_kind=source.kind,
                        uploaded_by=me,
                        original_filename_display=display_name,
                        row_count=len(read.rows),
                    )
                audit.record(
                    AuditAction.SIDEQUEST_RESULTS_UPLOADED,
                    actor=me,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    event_ref=event.ref,
                    actor_permission=_audit_permission(me, proctor=_holds_proctor(me, context, now)),
                    target=("result_file", existing.ref),
                    metadata={
                        "stage": "stored",
                        "session_ref": session.ref,
                        "event_ref": event.ref,
                        "result_file_ref": existing.ref,
                        "stored_file_ref": stored.ref,
                        "size_bytes": size,
                        "sha256": sha256,
                        "row_count": len(read.rows),
                    },
                )
            except IntegrityError as exc:
                if constraint_name(exc) != "sidequest_resultfile_session_sha_key":
                    raise
                # The same bytes were stored by a concurrent upload: replay the winner (R-b1).
                while created:
                    files.discard(created.pop())
                existing = ResultFile.objects.get(session_id=session.pk, sha256=sha256)
                replayed = True
        if read.missing or read.ambiguous:
            problem = _file_problem(read)
            if not replayed:
                audit.record(
                    AuditAction.SIDEQUEST_RESULTS_FILE_REFUSED,
                    actor=me,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    event_ref=event.ref,
                    target=("result_file", existing.ref),
                    metadata={
                        "reason_code": "MISSING_COLUMNS" if read.missing else "AMBIGUOUS_COLUMN",
                        "columns": _column_names(read),
                        "size_bytes": size,
                        "sha256": sha256,
                        "session_ref": session.ref,
                        "kept": True,
                    },
                )
        elif earlier is None:
            try:
                record = records.claim(
                    account_id=me.pk,
                    scope=IDEMPOTENCY_SCOPE,
                    key=idempotency_key,
                    request_hash=request_digest,
                    resource_ref=existing.ref,
                )
            except records.KeyConflict as clash:  # a concurrent request of this operator took the key
                raise errors.conflict(
                    "idempotency_key", "This Idempotency-Key is being used by another request."
                ) from clash
            records.complete(record, status_code=200, response={"result_file": existing.ref})
        result = existing
    return result, replayed, problem


def _column_names(read: SourceRead) -> list[str]:
    from . import columns as col

    if read.ambiguous:
        return [col.DISPLAY[read.ambiguous]]
    return [col.DISPLAY[name] for name in read.missing]


def _file_problem(read: SourceRead) -> errors.ApiError:
    from . import columns as col

    if read.ambiguous:
        return errors.ambiguous_column(col.DISPLAY[read.ambiguous])
    return errors.missing_columns(_column_names(read))


def _new_ref() -> str:
    return refs.new_ref("RF-")


def _audit_processed(result_file, pre, actor_id, counts, correlation_id, source_address):
    with transaction.atomic():
        me = lock_actor(actor_id, roles=scope.OPERATOR_ROLES)
        audit.record(
            AuditAction.SIDEQUEST_RESULTS_UPLOADED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=pre.activity.event.ref,
            target=("result_file", result_file.ref),
            metadata={
                "stage": "processed",
                "session_ref": pre.ref,
                "event_ref": pre.activity.event.ref,
                "result_file_ref": result_file.ref,
                "counts": dict(counts),
            },
        )


# --- the rows (Tx-R) --------------------------------------------------------------------------------------


@dataclass
class _Pick:
    attempt_id: int
    participant_id: int
    duplicate: bool = False


def _insert_row(
    result_file_id: int,
    raw: RawRow,
    parsed: parsing.ParsedRow,
    outcome: str,
    check: str,
    message: str,
    attempt_id,
) -> ResultRow | None:
    """Insert the row inside a savepoint. None when the row already exists (a resumed or concurrent run)."""
    try:
        with transaction.atomic():
            return ResultRow.objects.create(
                result_file_id=result_file_id,
                row_number=raw.row_number,
                outcome=outcome,
                check_failed=check[:64],
                message=message[:200],
                attempt_id=attempt_id,
                unique_user_id=parsed.unique_user_id,
                sap_id=parsed.sap_id,
                handle=parsed.handle,
                event_ref=parsed.event_ref,
                festival_day=parsed.day,
                attempt_number=parsed.attempt_number,
                tier_code=parsed.tier_code,
                accuracy=parsed.accuracy,
                time_taken_ms=parsed.time_taken_ms,
                score=parsed.score,
                speed=parsed.speed,
                error_count=parsed.error_count,
                external_result_id=parsed.external_result_id,
                terminal_code=parsed.terminal_code,
            )
    except IntegrityError as exc:
        if constraint_name(exc) != "sidequest_resultrow_file_row_key":
            raise
        return None


def _participant(field_name: str, value: str) -> int | None:
    if not value:
        return None
    return (
        Account.objects.filter(role=Role.PARTICIPANT, **{field_name: value})
        .values_list("pk", flat=True)
        .first()
    )


def _find(session: LabSession, parsed: parsing.ParsedRow) -> tuple[_Pick | None, str]:
    """A plain read: which attempt this row names. (pick, reason when none)."""
    rows = list(
        Attempt.objects.filter(
            Q(session_id=session.pk)
            | Q(
                session__isnull=True,
                is_retrospective=True,
                activity_id=session.activity_id,
                festival_day=session.day_id,
            ),
            external_handle__iexact=parsed.handle,
        )
        .order_by("attempt_number_for_day", "id")
        .values("id", "participant_id", "state", "result_row_id", "attempt_number_for_day")
    )
    open_rows = [r for r in rows if r["result_row_id"] is None and r["state"] in OPEN_STATES]
    done_rows = [r for r in rows if r["result_row_id"] is not None]
    number = parsed.attempt_number
    if open_rows:
        by_number = [r for r in open_rows if number is not None and r["attempt_number_for_day"] == number]
        if len(by_number) == 1:
            chosen = by_number[0]
        elif len(open_rows) == 1:
            chosen = open_rows[0]
        else:
            return None, AMBIGUOUS_HANDLE
        return _Pick(chosen["id"], chosen["participant_id"]), ""
    if done_rows:
        by_number = [r for r in done_rows if number is not None and r["attempt_number_for_day"] == number]
        chosen = (
            by_number[0]
            if len(by_number) == 1
            else (done_rows[0] if len(done_rows) == 1 and number is None else None)
        )
        if chosen is not None:
            return _Pick(chosen["id"], chosen["participant_id"], duplicate=True), ""
    return None, NO_MATCH


def _apply_row(
    raw: RawRow,
    *,
    read: SourceRead,
    result_file_id: int,
    session_id: int,
    actor_id: int,
    festival_start,
    correlation_id,
    source_address,
) -> None:
    session = LabSession.objects.select_related("activity__event").get(pk=session_id)
    parsed = parsing.parse(
        raw.values, milliseconds=read.milliseconds, date1904=read.date1904, festival_start=festival_start
    )
    if not parsed.ok:
        field_name, code = parsed.first_problem()
        _finish_without_attempt(
            result_file_id, session, raw, parsed, RowOutcome.REJECTED_ROW, code,
            f"{field_name}: {ROW_MESSAGES[code]}", actor_id,
        )  # fmt: skip
        return
    uid_participant = _participant("unique_user_id", parsed.unique_user_id)
    sap_participant = _participant("sap_id", parsed.sap_id)
    if uid_participant is None or (parsed.sap_id and sap_participant is None):
        _finish_without_attempt(
            result_file_id, session, raw, parsed, RowOutcome.REJECTED_ROW, IDENTITY_NOT_FOUND,
            ROW_MESSAGES[IDENTITY_NOT_FOUND], actor_id,
        )  # fmt: skip
        return
    if (
        session.activity.quest_type == QuestType.MYSTERY
        and (not parsed.sap_id or sap_participant == uid_participant)
        and parsed.day == session.day_id
    ):
        from . import mystery_verification  # it imports this module

        mystery_verification.ensure_import_attempt(
            session, participant_id=uid_participant, handle=parsed.handle, actor_id=actor_id
        )
    pick, why = _find(session, parsed)
    if pick is None:
        _finish_without_attempt(
            result_file_id, session, raw, parsed, RowOutcome.UNMATCHED, why, ROW_MESSAGES[why], actor_id
        )
        return
    _finish_matched(
        raw=raw,
        parsed=parsed,
        pick=pick,
        result_file_id=result_file_id,
        session_id=session_id,
        actor_id=actor_id,
        identity_ok=(uid_participant == pick.participant_id)
        and (not parsed.sap_id or sap_participant == pick.participant_id),
        correlation_id=correlation_id,
        source_address=source_address,
    )


def _lock_for_row(
    actor_id: int, session: LabSession, *, participant_id: int | None = None, attempt_id: int | None = None
):
    """G0, G1, G9, then G12 in the fixed order (counter, session, participant limit, attempt), the instant
    read AFTER every lock, then the authority re-check. A row that names no attempt takes only the session.
    Returns (me, session, counter or None, now, context, window)."""
    event = session.activity.event
    sq_locks.day_lock(session.day_id, shared=True)  # G0
    me = lock_actor(
        actor_id, roles=scope.OPERATOR_ROLES, also=[] if participant_id is None else [participant_id]
    )  # G1
    assigned = me.role == Role.EVENT_COORDINATOR and is_assigned_under_share_lock(me.pk, event.pk)  # G9
    counter = sq_locks.lock_counter(sq_locks.SHARE) if participant_id is not None else None  # G12
    locked = sq_locks.lock_session(session.pk, sq_locks.SHARE)
    if participant_id is not None:
        sq_locks.lock_participant_limit(participant_id)
    if attempt_id is not None:
        event_locks.lock_rows(Attempt, [attempt_id], sq_locks.NO_KEY_UPDATE)
    now = clock.instant()  # after every lock
    window = SideQuestSettings.objects.get(pk=1).result_upload_window_minutes
    context = scope.require_uploader(
        me, locked, event=event, assigned=assigned, now=now, window_minutes=window
    )  # a Proctor revoked mid-import stops here (403)
    return me, locked, counter, now, context, window


def _finish_without_attempt(result_file_id, session, raw, parsed, outcome, check, message, actor_id) -> None:
    with transaction.atomic():
        _lock_for_row(actor_id, session)
        _insert_row(result_file_id, raw, parsed, outcome, check, message, None)


def _finish_matched(
    *, raw, parsed, pick, result_file_id, session_id, actor_id, identity_ok, correlation_id, source_address
) -> None:
    session = LabSession.objects.select_related("activity__event").get(pk=session_id)
    event = session.activity.event
    with transaction.atomic():
        me, session, _counter, now, context, window = _lock_for_row(
            actor_id, session, participant_id=pick.participant_id, attempt_id=pick.attempt_id
        )
        attempt = Attempt.objects.select_related("tier", "terminal_assigned", "activity").get(
            pk=pick.attempt_id
        )
        if ResultRow.objects.filter(result_file_id=result_file_id, row_number=raw.row_number).exists():
            return  # a concurrent or earlier run finished this row
        if attempt.result_row_id is not None:  # re-judged under the lock (R-b2)
            _insert_row(
                result_file_id, raw, parsed, RowOutcome.DUPLICATE, "ATTEMPT_HAS_RESULT",
                ROW_MESSAGES["ATTEMPT_HAS_RESULT"], attempt.pk,
            )  # fmt: skip
            return
        if attempt.state not in OPEN_STATES:
            _insert_row(
                result_file_id, raw, parsed, RowOutcome.UNMATCHED, NO_MATCH, ROW_MESSAGES[NO_MATCH], None
            )
            return
        completed_at = routing.effective_completed_at(
            attempt, parsed.time_taken_ms, started_at=attempt.started_at
        )
        evaluation = limits.evaluate(
            limits.build_context(
                participant_id=attempt.participant_id,
                activity=attempt.activity,
                tier=attempt.tier,
                day=attempt.festival_day,
            )
        )
        decision = routing.decide(
            attempt=attempt,
            tier=tier_as_attempted(attempt, attempt.tier),
            session=session,
            event_refs=frozenset({event.ref.upper(), event.slug.upper()}),
            parsed=parsed,
            terminal_code=attempt.terminal_assigned.code if attempt.terminal_assigned_id else "",
            identity_ok=identity_ok,
            limit_exceeded=evaluation.remaining is not None and evaluation.remaining < 0,
            now=now,
            window_minutes=window,
            completed_at=completed_at,
        )
        row = _insert_row(
            result_file_id, raw, parsed, decision.outcome, decision.check_failed, decision.message, attempt.pk
        )
        if row is None:
            return
        previous = attempt.state
        attempt_service.apply_result(
            attempt,
            decision.new_state,
            _result_fields(parsed, row, result_file_id, decision, now),
            completed_at=completed_at,
        )
        participant = Account.objects.get(pk=attempt.participant_id)
        audit.record(
            AuditAction.SIDEQUEST_RESULT_APPLIED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            participant=participant_of(participant),
            event_ref=event.ref,
            actor_permission=_audit_permission(me, proctor=_holds_proctor(me, context, now)),
            terminal_ref=attempt.terminal_assigned.code if attempt.terminal_assigned_id else "",
            target=("sidequest_attempt", attempt.ref),
            previous_status=previous,
            new_status=attempt.state,
            metadata={
                "session_ref": session.ref,
                "event_ref": event.ref,
                "result_file_id": result_file_id,
                "row_number": raw.row_number,
                "attempt_ref": attempt.ref,
                "participant_id": attempt.participant_id,
                "outcome": decision.outcome,
                "reasons": list(decision.reasons),
            },
        )


def _result_fields(parsed, row: ResultRow, result_file_id: int, decision, now: datetime) -> dict[str, object]:
    return {
        "result_file_id": result_file_id,
        "result_row_id": row.pk,
        "terminal_reported": parsed.terminal_code,
        "score": parsed.score,
        "speed": parsed.speed,
        "accuracy": parsed.accuracy,
        "time_taken_ms": parsed.time_taken_ms,
        "error_count": parsed.error_count,
        "external_result_id": parsed.external_result_id,
        "review_reason": decision.review_reason,
        "review_reasons": list(decision.reasons),
        "submitted_at": now,
    }
