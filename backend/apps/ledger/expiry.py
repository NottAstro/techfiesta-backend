"""The coin expiry sweep and scoped cohort expiry (4.11b plan; FR-TOP-17 to 20c; ED-12, ED-C6).

A *run* (`ExpiryRun`) is one application of an expiry: the scheduled GLOBAL sweep at the Admin-set timestamp
(FR-TOP-18) or a COHORT expiry that an Admin applied (ED-C6). It is processed in batches by a cursor over
participant ids. Per participant, in its own transaction and under the ledger lock (G1 then G3, as every
posting), the run expires `balance - active holds` (ED-12) as one SYSTEM `EXPIRY` keyed by the run, then marks
every ACTIVE hold of that participant (`HoldExpiryMark`), so that a later release, stake return or bonus from
it is expired by the engine (`Session._expire_after`). A rerun, or a second worker, meets the key and writes
nothing twice. FR-TOP-26: the amount is the single-pool available balance; no per-source lot is tracked.

The scheduled sweep compares `clock.posting_instant()` with `coin_expiry_at`, the same instant and the same
`>=` as the spending cut-off (`engine._check_account_and_cutoff`), so the sweep begins exactly when spending
closes (FR-TOP-17). An extension before the run starts means no run (AT-TOP-11c); one that arrives
mid-run ends
the run `SUPERSEDED` and keeps what was already written (FR-TOP-20c: restoring is by compensating credits).
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass

from django.db import IntegrityError, connection, transaction
from django.db.models import Count, F, Sum
from django.db.models.functions import Greatest

from apps.accounts.models import Account, ParticipantType, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.festival.models import Campus, PlatformSettings

from . import clock, engine, keys
from .corrections import KEY_PATTERN as REQUEST_KEY_PATTERN
from .engine import _clean_reason as clean_reason
from .errors import LedgerRefusal
from .models import Balance, ExpiryCohort, ExpiryRun, Hold, HoldExpiryMark, LedgerEntry
from .types import EntryType, HoldState

logger = logging.getLogger(__name__)

BATCH = 500
MAX_BATCHES_PER_TICK = 20
GLOBAL, COHORT = "GLOBAL", "COHORT"
RUNNING, DONE, SUPERSEDED = "RUNNING", "DONE", "SUPERSEDED"
COHORT_PREFIX, RUN_PREFIX = "XC-", "XR-"
SCHEDULED_REASON = "The configured coin expiry timestamp passed."
COHORT_TYPES = (ParticipantType.NMIMS.value, ParticipantType.EXTERNAL.value)
MAX_NAME = 100
MIN_COHORT_PARTICIPANTS = 10  # ED-C25 (owner, 17 December): a smaller group is in effect named individuals
RUN_LOCK_KEY = int.from_bytes(
    hashlib.sha256(b"techfiesta.ledger.coin_expiry_job").digest()[:8], "big", signed=True
)


@dataclass(frozen=True)
class Preview:
    count: int
    total: int


@dataclass(frozen=True)
class Applied:
    run: ExpiryRun
    replayed: bool = False


# --- Errors -------------------------------------------------------------------------------------------------


def _invalid(errors: dict[str, str]) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, "The request is invalid.", status=400, errors=errors)


def _conflict(field: str, message: str, *, extra: dict | None = None) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={field: message}, extra=extra)


def not_found(what: str) -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, f"There is no such {what}.", status=404)


# --- Scope --------------------------------------------------------------------------------------------------


def _scope(cohort: ExpiryCohort | None):
    """Balance rows of PARTICIPANT accounts that hold coins; for a cohort, only those whose stored attributes
    match it (participant type and campus). Never a list of people (ED-C6)."""
    rows = Balance.objects.filter(participant__role=Role.PARTICIPANT, balance__gt=0)
    if cohort is not None:
        if cohort.participant_type is not None:
            rows = rows.filter(participant__participant_type=cohort.participant_type)
        if cohort.campus_id is not None:
            rows = rows.filter(participant__campus_id=cohort.campus_id)
    return rows


def _in_scope(cohort: ExpiryCohort | None, account: Account) -> bool:
    """The same rule on the account row locked by the posting."""
    if account.role != Role.PARTICIPANT:
        return False
    if cohort is None:
        return True
    if cohort.participant_type is not None and account.participant_type != cohort.participant_type:
        return False
    return cohort.campus_id is None or account.campus_id == cohort.campus_id


def _require_minimum(cohort: ExpiryCohort) -> None:
    """ED-C25: the cohort's members are every participant account matching its attributes, with or without
    coins. 409 below the minimum."""
    members = Account.objects.filter(role=Role.PARTICIPANT)
    if cohort.participant_type is not None:
        members = members.filter(participant_type=cohort.participant_type)
    if cohort.campus_id is not None:
        members = members.filter(campus_id=cohort.campus_id)
    if members[:MIN_COHORT_PARTICIPANTS].count() < MIN_COHORT_PARTICIPANTS:
        raise _conflict(
            "cohort",
            f"A cohort expiry needs at least {MIN_COHORT_PARTICIPANTS} participants in the cohort.",
        )


def preview(cohort: ExpiryCohort) -> Preview:
    """The dry run: how many participants would lose coins, and how many coins in all (balance minus active
    holds). It writes nothing (ED-C6). Apply calls it too, so both refuse a cohort below the ED-C25
    minimum."""
    _require_minimum(cohort)
    found = (
        _scope(cohort)
        .filter(balance__gt=F("held"))
        .aggregate(count=Count("participant_id"), total=Sum(F("balance") - F("held")))
    )
    return Preview(count=found["count"] or 0, total=int(found["total"] or 0))


# --- Cohorts ------------------------------------------------------------------------------------------------


def _new_ref(model, prefix: str) -> str:
    for _ in range(keys.MAX_ATTEMPTS):
        ref = keys.new_ref(prefix)
        if not model.objects.filter(ref=ref).exists():
            return ref
    raise RuntimeError("Could not draw a fresh reference.")


def create_cohort(
    *, actor_id: int, name: object, participant_type: object, campus_id: object, correlation_id: uuid.UUID
) -> ExpiryCohort:
    """An Admin defines a cohort by stored attributes (ED-C6). Audited. 409 on a duplicate name."""
    errors: dict[str, str] = {}
    clean_name = name.strip() if isinstance(name, str) else ""
    if not clean_name or len(clean_name) > MAX_NAME or any(not ch.isprintable() for ch in clean_name):
        errors["name"] = f"A name of 1 to {MAX_NAME} printable characters is required."
    if participant_type is not None and participant_type not in COHORT_TYPES:
        errors["participant_type"] = "Use one of: " + ", ".join(COHORT_TYPES) + "."
    if campus_id is not None and (type(campus_id) is not int or campus_id < 1):
        errors["campus_id"] = "A campus id is a positive whole number."
    if participant_type is None and campus_id is None and not errors:
        errors["participant_type"] = "Define the cohort by a participant type, a campus, or both."
    if campus_id is not None and participant_type != ParticipantType.NMIMS.value and not errors:
        errors["campus_id"] = "A campus applies to NMIMS participants only."
    if errors:
        raise _invalid(errors)
    return engine.run(
        lambda: _create_cohort(actor_id, clean_name, participant_type, campus_id, correlation_id)
    )


def _create_cohort(actor_id, name, participant_type, campus_id, correlation_id) -> ExpiryCohort:
    with transaction.atomic():
        actor = current_actor(actor_id, roles={Role.ADMIN}, lock="share")
        if campus_id is not None and not Campus.objects.filter(pk=campus_id).exists():
            raise _invalid({"campus_id": "There is no such campus."})
        if ExpiryCohort.objects.filter(name=name).exists():
            raise _conflict("name", "A cohort with that name already exists.")
        try:
            with transaction.atomic():
                cohort = ExpiryCohort.objects.create(
                    ref=_new_ref(ExpiryCohort, COHORT_PREFIX),
                    name=name,
                    participant_type=participant_type,
                    campus_id=campus_id,
                    created_by=actor,
                )
        except IntegrityError as exc:
            if engine.constraint_of(exc) == "ledger_expcohort_name_key":
                raise _conflict("name", "A cohort with that name already exists.") from exc
            raise
        audit.record(
            AuditAction.COINS_EXPIRY_COHORT_CREATED,
            actor=actor,
            correlation_id=correlation_id,
            target=("expiry_cohort", cohort.ref),
            metadata={
                "cohort": cohort.ref,
                "participant_type": participant_type or "",
                "campus_id": campus_id,
            },
        )
        return cohort


def get_cohort(ref: object) -> ExpiryCohort:
    cohort = ExpiryCohort.objects.filter(ref=ref).first() if isinstance(ref, str) else None
    if cohort is None:
        raise not_found("cohort")
    return cohort


def get_run(ref: object) -> ExpiryRun:
    run = ExpiryRun.objects.select_related("cohort").filter(ref=ref).first() if isinstance(ref, str) else None
    if run is None:
        raise not_found("expiry run")
    return run


# --- Apply (ED-C6: reason and dry run) ---------------------------------------------------------------------


def apply_cohort(
    *,
    actor_id: int,
    cohort_ref: object,
    reason: object,
    confirm_count: object,
    confirm_total: object,
    request_key: object,
    correlation_id: uuid.UUID,
) -> Applied:
    """Apply an expiry to one cohort. Needs a reason and the figures of a dry run, which must still match
    (the Admin repeats the dry run otherwise: 409 with the current figures). Creates the run and returns at
    once; the batches are processed by `advance` (queued after commit and by the beat job)."""
    errors: dict[str, str] = {}
    clean = ""
    try:
        clean = clean_reason(reason, required=True)
    except LedgerRefusal as refusal:
        errors["reason"] = refusal.message
    for name, value in (("confirm_count", confirm_count), ("confirm_total", confirm_total)):
        if type(value) is not int or value < 0:
            errors[name] = "Send the figure from the dry run (a whole number)."
    if not isinstance(request_key, str) or not REQUEST_KEY_PATTERN.fullmatch(request_key):
        errors["idempotency_key"] = "An Idempotency-Key of 8 to 64 letters, digits, - or _ is required."
    if errors:
        raise _invalid(errors)
    return engine.run(
        lambda: _apply(actor_id, cohort_ref, clean, confirm_count, confirm_total, request_key, correlation_id)
    )


def _digest(cohort_ref: str, reason: str, count: int, total: int) -> str:
    body = json.dumps(
        {"cohort": cohort_ref, "reason": reason, "count": count, "total": total}, sort_keys=True
    )
    return hashlib.sha256(body.encode()).hexdigest()


def _apply(
    actor_id, cohort_ref, reason, confirm_count, confirm_total, request_key, correlation_id
) -> Applied:
    with transaction.atomic():
        actor = current_actor(actor_id, roles={Role.ADMIN}, lock="share")  # AUD-30: as stored now
        cohort = get_cohort(cohort_ref)
        digest = _digest(cohort.ref, reason, confirm_count, confirm_total)
        existing = ExpiryRun.objects.filter(requested_by=actor, request_key=request_key).first()
        if existing is not None:
            if existing.request_hash != digest:
                raise _conflict("idempotency_key", "That Idempotency-Key was used with a different request.")
            return Applied(existing, replayed=True)
        current = preview(cohort)
        if current.count == 0:
            raise _conflict("confirm_count", "Nothing would expire for this cohort.")
        if (current.count, current.total) != (confirm_count, confirm_total):
            raise _conflict(
                "confirm_total",
                "The dry run no longer matches; repeat it and confirm the new figures.",
                extra={"dry_run": {"count": current.count, "total": current.total}},
            )
        try:
            with transaction.atomic():
                run = ExpiryRun.objects.create(
                    ref=_new_ref(ExpiryRun, RUN_PREFIX),
                    kind=COHORT,
                    cohort=cohort,
                    state=RUNNING,
                    reason=reason,
                    requested_by=actor,
                    request_key=request_key,
                    request_hash=digest,
                    preview_count=current.count,
                    preview_total=current.total,
                    correlation_id=correlation_id,
                )
        except IntegrityError as exc:
            if engine.constraint_of(exc) != "ledger_exprun_request_key":
                raise
            # L-4: the same key arrived on two connections at once; the loser answers as a replay.
            winner = ExpiryRun.objects.get(requested_by=actor, request_key=request_key)
            if winner.request_hash != digest:
                raise _conflict(
                    "idempotency_key", "That Idempotency-Key was used with a different request."
                ) from exc
            return Applied(winner, replayed=True)
        audit.record(
            AuditAction.COINS_EXPIRY_RUN_STARTED,
            actor=actor,
            correlation_id=correlation_id,
            target=("expiry_run", run.ref),
            reason=reason,
            metadata={
                "run": run.ref,
                "kind": COHORT,
                "cohort": cohort.ref,
                "participant_type": cohort.participant_type or "",
                "campus_id": cohort.campus_id,
                "dry_run_count": current.count,
                "dry_run_total": current.total,
            },
        )
        transaction.on_commit(_queue)
        return Applied(run)


def _queue() -> None:
    from .tasks import run_coin_expiry

    try:
        run_coin_expiry.delay()
    except Exception:  # the beat job picks the run up within a minute
        logger.exception("Queueing the coin expiry job failed; the next beat run will process the run.")


# --- The scheduled sweep ------------------------------------------------------------------------------------


def ensure_global_run() -> ExpiryRun | None:
    """FR-TOP-17, 18: once `coin_expiry_at` is set and reached (the cut-off's own instant and comparison), the
    GLOBAL run for that timestamp exists, created once. None while no timestamp is set or it is still
    ahead."""
    expiry_at = PlatformSettings.objects.values_list("coin_expiry_at", flat=True).get(pk=1)
    if expiry_at is None or clock.posting_instant() < expiry_at:
        return None
    # M-2: a SUPERSEDED run no longer holds its timestamp: reverting to it runs again (keys are per run).
    existing = ExpiryRun.objects.filter(kind=GLOBAL, expiry_at=expiry_at).exclude(state=SUPERSEDED).first()
    if existing is not None:
        return existing
    correlation_id = audit.new_correlation_id()
    try:
        with transaction.atomic():
            run = ExpiryRun.objects.create(
                ref=_new_ref(ExpiryRun, RUN_PREFIX),
                kind=GLOBAL,
                expiry_at=expiry_at,
                state=RUNNING,
                reason=SCHEDULED_REASON,
                correlation_id=correlation_id,
            )
            audit.record(
                AuditAction.COINS_EXPIRY_RUN_STARTED,
                actor=audit.SYSTEM,
                correlation_id=correlation_id,
                target=("expiry_run", run.ref),
                reason=SCHEDULED_REASON,
                metadata={"run": run.ref, "kind": GLOBAL, "expiry_at": expiry_at.isoformat()},
            )
            return run
    except IntegrityError as exc:
        if engine.constraint_of(exc) != "ledger_exprun_global_key":
            raise
        return ExpiryRun.objects.filter(kind=GLOBAL, expiry_at=expiry_at).exclude(state=SUPERSEDED).first()


def _expire_one(run_id: int, participant_id: int) -> bool:
    """One participant, one transaction: the sweep's EXPIRY (if any coins are available) and the hold
    marks."""
    with transaction.atomic():
        session = engine.lock(participants=[participant_id], actor=engine.Actor.system())
        run = ExpiryRun.objects.select_related("cohort").get(pk=run_id)
        if not _in_scope(run.cohort, session.accounts[participant_id]):
            return False
        if run.kind == GLOBAL:
            # M-1: judged again under the lock. An extension after the batch began, or a posting
            # instant before
            # the run's timestamp, spares the participant. The settings row is not locked, so a change landing
            # between this read and the write remains possible and is accepted (ED-C24 note).
            current = engine._read_settings().coin_expiry_at
            if current != run.expiry_at or session.instant < run.expiry_at:
                return False
        entry = session.expire_available(
            participant=participant_id, run_ref=run.ref, correlation_id=run.correlation_id
        )
        held = Hold.objects.filter(participant_id=participant_id, state=HoldState.ACTIVE.value)
        HoldExpiryMark.objects.bulk_create(
            [
                HoldExpiryMark(hold_id=hold_id, run_id=run.pk, created_at=session.instant)
                for hold_id in held.values_list("id", flat=True)
            ],
            ignore_conflicts=True,
        )
        return entry is not None and not entry.replayed


def advance(run_id: int, *, limit: int = BATCH) -> tuple[int, bool]:
    """Process one batch of a run. Returns (entries written, whether the run has ended). A failure on one
    participant is logged and stops the batch before the cursor moves past it."""
    run = ExpiryRun.objects.select_related("cohort").filter(pk=run_id).first()
    if run is None or run.state != RUNNING:
        return 0, True
    if run.kind == GLOBAL:
        current = PlatformSettings.objects.values_list("coin_expiry_at", flat=True).get(pk=1)
        if current != run.expiry_at:  # extended (or cleared) mid-run: FR-TOP-20c, keep what was written
            _finish(run.pk, SUPERSEDED)
            return 0, True
    ids = list(
        _scope(run.cohort)
        .filter(participant_id__gt=run.last_participant_id)
        .order_by("participant_id")
        .values_list("participant_id", flat=True)[:limit]
    )
    written, last = 0, run.last_participant_id
    for participant_id in ids:
        try:
            if engine.run(lambda pid=participant_id: _expire_one(run.pk, pid)):
                written += 1
        except Exception:
            logger.exception(
                "Expiring participant %s in run %s failed; the run retries it.", participant_id, run.ref
            )
            break
        last = participant_id
    else:
        if len(ids) < limit:
            _move_cursor(run.pk, last)
            _finish(run.pk, DONE)
            return written, True
    _move_cursor(run.pk, last)
    return written, False


def _move_cursor(run_id: int, last: int) -> None:
    ExpiryRun.objects.filter(pk=run_id, state=RUNNING).update(
        last_participant_id=Greatest(F("last_participant_id"), last)
    )


def _finish(run_id: int, state: str) -> None:
    """End a run once: totals are counted from its entries (never incremented, so no worker double counts)."""
    with transaction.atomic():
        run = ExpiryRun.objects.select_for_update().get(pk=run_id)
        if run.state != RUNNING:
            return
        written = LedgerEntry.objects.filter(
            type=EntryType.EXPIRY.value, source_type="expiry_run", source_id=run.ref
        ).aggregate(count=Count("id"), total=Sum("amount"))
        run.state = state
        run.affected_count = written["count"] or 0
        run.total_expired = int(written["total"] or 0)
        run.completed_at = clock.posting_instant()
        run.save(update_fields=["state", "affected_count", "total_expired", "completed_at"])
        audit.record(
            AuditAction.COINS_EXPIRY_RUN_COMPLETED,
            actor=audit.SYSTEM,
            correlation_id=run.correlation_id,
            target=("expiry_run", run.ref),
            metadata={
                "run": run.ref,
                "kind": run.kind,
                "state": state,
                "affected_count": run.affected_count,
                "total_expired": run.total_expired,
            },
        )


def run_due(*, limit: int = BATCH) -> int:
    """The beat job's body: create the GLOBAL run when due, then advance every RUNNING run (up to
    `MAX_BATCHES_PER_TICK` batches each). Returns the number of EXPIRY entries written."""
    # L-3: a singleton job (RELIABILITY_AND_LOCKING 2.2a): a second copy skips instead of racing the first.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [RUN_LOCK_KEY])
        if not cursor.fetchone()[0]:
            return 0
    try:
        return _run_due(limit)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [RUN_LOCK_KEY])


def _run_due(limit: int) -> int:
    ensure_global_run()
    written = 0
    for run_id in list(ExpiryRun.objects.filter(state=RUNNING).order_by("id").values_list("id", flat=True)):
        for _ in range(MAX_BATCHES_PER_TICK):
            count, ended = advance(run_id, limit=limit)
            written += count
            if ended:
                break
    return written
