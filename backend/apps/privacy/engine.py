"""The purge engine (PG-13, PG-15, D-6, D-7): begin after the cooling-off, batches, FINALISE, stall recovery.

One transaction per batch, under the run lock (G0): gates, accounts (G1, `SKIP LOCKED`), derived rows (G2),
audit, cursor, `SET CONSTRAINTS ALL IMMEDIATE`, and only then the irreversible file deletions, then commit.
A crash before commit leaves the rows untouched and the bytes possibly gone; the retry reports them absent."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta

from django.db import connection, transaction
from django.utils import timezone

from apps.accommodation import purge_hooks as accommodation_hooks
from apps.accounts import purge_hooks as account_hooks
from apps.accounts import retention
from apps.accounts import storage as account_storage
from apps.accounts.models import Account, ParticipantType, Role
from apps.audit.actions import AuditAction
from apps.challenges import purge_hooks as challenge_hooks
from apps.files import purge_hooks as file_hooks
from apps.files.models import StoredFile
from apps.idempotency import purge_hooks as idempotency_hooks
from apps.notifications import purge_hooks as notification_hooks
from apps.registrations import purge_hooks as registration_hooks
from apps.sidequest import purge_hooks as sidequest_hooks

from . import emails, gates, service
from .models import PurgeRun
from .types import (
    BATCH_SIZE,
    IDEMPOTENCY_EXPIRY_HOURS,
    MAX_BATCH_ERRORS,
    MAX_PASSES,
    ORPHAN_MIN_AGE_HOURS,
    STALL_MINUTES,
    HaltCause,
    Phase,
    RunState,
)

logger = logging.getLogger(__name__)
MORE, STOP = "MORE", "STOP"
GATE_CAUSES = {
    "RETENTION_CHANGED": HaltCause.RETENTION_CHANGED,
    "STARTER_INACTIVE": HaltCause.STARTER_INACTIVE,
}


def after_files_deleted() -> None:
    """Called after a batch deleted its files and before it commits. A no-op; tests replace it."""


def _halt_for_gate(run: PurgeRun, code: str) -> None:
    service.halt_locked(run, cause=GATE_CAUSES.get(code, HaltCause.GATE), code=code)


class StorageUnavailable(OSError):
    """A private directory the purge deletes from is not visible or not writable."""


def _require_storage() -> None:
    """Every storage root that may hold something to delete, checked before any write. A missing directory is
    never read as "nothing there"."""
    store = account_storage.private_storage()
    needed = {store.location}
    external = Account.objects.filter(participant_type=ParticipantType.EXTERNAL)
    if external.exists() or Account.objects.exclude(id_document_ref="").exists():
        needed.add(store.path(account_storage.ID_DOCUMENT_DIR))
    needed |= {store.path(p) for p in StoredFile.objects.values_list("purpose", flat=True).distinct()}
    if not all(os.path.isdir(path) and os.access(path, os.W_OK) for path in needed):
        raise StorageUnavailable("A private file directory is not usable by this process.")


def record_failure(run_id: int) -> None:
    """Count a failed batch in its own transaction; halt after MAX_BATCH_ERRORS in a row."""
    with transaction.atomic():
        run = PurgeRun.objects.select_for_update().filter(pk=run_id).first()
        if run is None or run.state != RunState.PURGING:
            return
        run.error_count += 1
        if run.error_count >= MAX_BATCH_ERRORS:
            service.halt_locked(run, cause=HaltCause.BATCH_ERRORS)
        else:
            run.save(update_fields=["error_count"])


# --- begin and stall recovery -------------------------------------------------------------------------------


def begin_due(*, now: datetime | None = None) -> int:
    """PG-23: move every COOLING_OFF run whose wait has passed to PURGING, if every gate still passes."""
    now = now or timezone.now()
    due = PurgeRun.objects.filter(state=RunState.COOLING_OFF, purge_not_before__lte=now)
    begun = 0
    for pk in list(due.values_list("pk", flat=True)):
        with transaction.atomic():
            run = PurgeRun.objects.select_for_update().get(pk=pk)
            if run.state != RunState.COOLING_OFF or run.purge_not_before > now:
                continue
            failed = gates.failures("begin", run=run, lock=True)
            if failed:
                _halt_for_gate(run, failed[0].code)
                continue
            if service.in_scope(run).exists() and service.usable_export(run, now) is None:
                service.halt_locked(run, cause=HaltCause.NO_EXPORT)
                continue
            run.state, run.purge_begun_at, run.heartbeat_at = RunState.PURGING, now, now
            run.save()
            service.record_step(AuditAction.PRIVACY_PURGE_BEGUN, run)
            emails.notify("BEGIN", actor_id=None, run_id=run.pk, correlation_id=run.correlation_id)
            service.queue_purge(run.pk)
            begun += 1
    return begun


def resume_stalled(*, now: datetime | None = None) -> int:
    """Re-queue a PURGING run whose worker stopped. A HALTED run is never touched."""
    now = now or timezone.now()
    stalled = PurgeRun.objects.filter(
        state=RunState.PURGING, heartbeat_at__lt=now - timedelta(minutes=STALL_MINUTES)
    )
    ids = list(stalled.values_list("pk", flat=True))
    for pk in ids:
        service.queue_purge(pk)
    return len(ids)


# --- the run ------------------------------------------------------------------------------------------------


def run_batch(run_id: int, *, now: datetime | None = None) -> str:
    """One transaction. MORE: call again; STOP: halted, completed, or not this worker's business."""
    with transaction.atomic():
        run = PurgeRun.objects.select_for_update().filter(pk=run_id).first()
        if run is None or run.state != RunState.PURGING:
            return STOP
        failed = gates.failures("batch", run=run, lock=True)
        if failed:
            _halt_for_gate(run, failed[0].code)
            return STOP
        now = now or timezone.now()
        _require_storage()
        _mark_purge_transaction(run)
        run.error_count = 0
        if run.phase == Phase.FINALISE:
            return _finalise(run, now)
        exported = service.usable_export(run, now)
        if exported is None:
            if service.in_scope(run).exists():
                service.halt_locked(run, cause=HaltCause.NO_EXPORT)
                return STOP
            exported = {}
        return _batch(run, now, exported)


def _mark_purge_transaction(run: PurgeRun) -> None:
    """The database's purge-only guards (privacy.0003) admit a clearing only when the transaction names a
    PURGING run. Local to the transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('techfiesta.purge_run', %s, true)", [run.ref])


def _blockers(run: PurgeRun, ids, exported: dict[int, str]) -> dict[str, set[int]]:
    found = service.blockers(ids)
    stale = service.stale_ids(run, ids, exported)
    if stale:
        found["CHANGED_SINCE_EXPORT"] = stale
    return found


def _remaining(run: PurgeRun) -> list[int]:
    return list(service.in_scope(run).values_list("pk", flat=True))


def _batch(run: PurgeRun, now: datetime, exported: dict[int, str]) -> str:
    accounts = list(
        service.in_scope(run)
        .filter(pk__gt=run.cursor)
        .order_by("pk")
        .select_for_update(skip_locked=True)[:BATCH_SIZE]
    )
    if not accounts:
        return _end_of_pass(run, now, exported)
    ids = [a.pk for a in accounts]
    blocked = set().union(*_blockers(run, ids, exported).values())  # decided under the account locks
    purged, counts, documents, stored = [], {}, [], []
    for account in accounts:
        if account.pk in blocked:
            continue
        names = retention._documents_of(account)
        names = [n for n in names if n]
        if not all(account_storage.is_generated_name(n) for n in names):
            blocked.add(account.pk)
            continue
        done, files = _purge_one(account, now)
        for key, value in done.items():
            counts[key] = counts.get(key, 0) + value
        if names:
            documents.append((account, names))
        stored.extend(files)
        purged.append(account.pk)
    run.cursor = ids[-1]
    run.batch_no += 1
    run.purged_count += len(purged)
    run.pass_purged += len(purged)
    run.heartbeat_at = now
    run.save()
    if purged:
        service.record_step(
            AuditAction.PRIVACY_PURGE_BATCH,
            run,
            batch=run.batch_no,
            account_ids=purged,
            blocked=len(blocked),
            counts={**counts, "files": len(stored), "id_documents": sum(len(n) for _, n in documents)},
        )
    _delete_bytes(documents, stored)
    after_files_deleted()
    return MORE


def _purge_one(account: Account, now: datetime) -> tuple[dict[str, int], list[str]]:
    """G2 order. Returns the counts and the stored-file names whose rows are now marked deleted."""
    pk = account.pk
    unique_user_id, sap_id = account.unique_user_id, account.sap_id  # before the pseudonym
    addresses = account_hooks.known_addresses(account)  # before the pending changes go
    counts = account_hooks.delete_derived_rows(pk)
    counts |= notification_hooks.purge_account(pk, addresses)
    counts |= accommodation_hooks.purge_account(pk, now=now)
    counts |= sidequest_hooks.purge_handle(pk)
    counts |= idempotency_hooks.purge_account(pk)
    files = list(sidequest_hooks.participant_files([pk]).select_for_update())
    files += challenge_hooks.participant_files([pk]).select_for_update()
    file_hooks.mark_deleted(files, now=now)
    account_hooks.pseudonymise(pk, now=now)
    # From here on: changes the database admits only for an account already marked purged.
    counts |= sidequest_hooks.clear_identifiers(pk, unique_user_id=unique_user_id, sap_id=sap_id)
    counts["team_names"] = registration_hooks.replace_names(pk)
    counts["held_slots"] = registration_hooks.expire_held(sap_id, now=now)
    counts["challenge_reasons"] = challenge_hooks.clear_reasons(pk)
    return counts, [f.storage_name for f in files]


def _sweep(now: datetime) -> tuple[dict[str, int], list[str]]:
    """FINALISE, everyone purged: what no single account reaches. Returns the counts and the raw result files
    whose bytes are to be deleted."""
    counts = {
        "held_slots": registration_hooks.expire_all_held(now=now),
        "team_names": registration_hooks.replace_remaining_names(),
        "result_rows": sidequest_hooks.clear_unclaimed_rows(),
    }
    files = list(sidequest_hooks.result_files().select_for_update())
    file_hooks.mark_deleted(files, now=now)
    sidequest_hooks.clear_file_names([f.pk for f in files])
    counts["result_files"] = len(files)
    return counts, [f.storage_name for f in files]


def _delete_bytes(documents, stored: list[str]) -> None:
    """Last in the transaction: nothing here can be rolled back."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    for account, names in documents:
        retention.delete_id_documents(account, names)
    for name in stored:
        file_hooks.delete_bytes(name)


def _end_of_pass(run: PurgeRun, now: datetime, exported: dict[int, str]) -> str:
    remaining = _remaining(run)
    run.heartbeat_at = now
    if not remaining:
        run.phase, run.skipped = Phase.FINALISE, {}
        run.save()
        return MORE
    found = _blockers(run, remaining, exported)
    all_blocked = set(remaining) <= set().union(*found.values())
    if run.pass_no >= MAX_PASSES or (run.pass_purged == 0 and all_blocked):
        service.halt_locked(
            run,
            cause=HaltCause.BLOCKERS,
            detail={"remaining": len(remaining), "blockers": service.blocker_report(found)},
        )
        return STOP
    run.pass_no, run.cursor, run.pass_purged = run.pass_no + 1, 0, 0
    run.save()
    return MORE


# --- FINALISE -----------------------------------------------------------------------------------------------


def _finalise(run: PurgeRun, now: datetime) -> str:
    run.heartbeat_at = now
    unpurged = len(_remaining(run))
    purged = Account.objects.filter(role=Role.PARTICIPANT, personal_data_purged_at__isnull=False)
    if unpurged:
        service.halt_locked(run, cause=HaltCause.INCOMPLETE_SCOPE, detail={"unpurged": unpurged})
        return STOP

    # PG-25: rows created for a purged account after its batch
    residue = [pk for pk in purged.values_list("pk", flat=True).iterator() if _has_residue(pk)]
    locked = list(purged.filter(pk__in=residue).order_by("pk").select_for_update(skip_locked=True))
    if len(locked) != len(residue):
        run.save(update_fields=["heartbeat_at"])
        return STOP  # busy: the stall task comes back
    stored: list[str] = []
    for account in locked:
        _, files = _purge_one(account, now)
        stored.extend(files)
    swept, result_names = _sweep(now)
    stored.extend(result_names)

    older_than = now - timedelta(hours=ORPHAN_MIN_AGE_HOURS)
    documents = account_hooks.id_document_orphans(older_than=older_than)
    orphans = file_hooks.orphan_names(older_than=older_than)
    left_behind = file_hooks.deleted_but_present()  # D-7
    idempotency = idempotency_hooks.purge_finished(older_than=now - timedelta(hours=IDEMPOTENCY_EXPIRY_HOURS))
    notes = accommodation_hooks.delete_access_notes()

    run.state, run.ended_at = RunState.COMPLETED, now
    run.save()
    service.record_step(
        AuditAction.PRIVACY_PURGE_COMPLETED,
        run,
        purged=run.purged_count,
        rescanned=len(locked),
        orphan_files=len(documents) + len(orphans) + len(left_behind),
        idempotency=idempotency,
        access_notes=notes,
        swept=swept,
        held_residue=[{"item": h["item"], "count": h["count"]} for h in service.held_residue()],
    )
    emails.notify("DONE", actor_id=None, run_id=run.pk, correlation_id=run.correlation_id)
    _delete_bytes([], stored + orphans + left_behind)
    for name in documents:
        account_storage.delete_generated_id_document(name)
    after_files_deleted()
    return STOP


def _has_residue(account_id: int) -> bool:
    return (
        account_hooks.has_residue(account_id)
        or notification_hooks.has_residue(account_id)
        or accommodation_hooks.has_residue(account_id)
        or sidequest_hooks.has_residue(account_id)
        or challenge_hooks.has_residue(account_id)
        or registration_hooks.has_residue(account_id)
        or idempotency_hooks.has_residue(account_id)
    )
