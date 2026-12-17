"""The Admin operations: dry run, attestations, the export run, download, cancel, start, halt, resume, close,
and the expiry of exports.

Lock order (plan 8.1): the acting Admin FOR SHARE, then the run row FOR UPDATE (G0). The acting Admin is
re-read as stored now (PG-28). The audit row is written before any export byte is released."""

from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.utils import timezone

from apps.accommodation import purge_hooks as accommodation_hooks
from apps.accommodation.models import HostelRequest, Occupant
from apps.accounts import purge_hooks as account_hooks
from apps.accounts import storage as account_storage
from apps.accounts import throttles
from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.challenges import purge_hooks as challenge_hooks
from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.files import purge_hooks as file_hooks
from apps.files.models import FilePurpose, StoredFile
from apps.idempotency import purge_hooks as idempotency_hooks
from apps.idempotency import records
from apps.ledger.models import AdjustmentRequest, Hold, ReversalRequest
from apps.notifications import purge_hooks as notification_hooks
from apps.payments import purge_hooks as payment_hooks
from apps.predictions.models import Stake
from apps.redemption.models import Redemption
from apps.registrations import purge_hooks as registration_hooks
from apps.registrations.models import RegistrationOrder
from apps.sidequest import purge_hooks as sidequest_hooks

from . import emails, errors, export, gates, inventory
from .models import Attestation, PurgeRun
from .types import (
    ACTIVE_STATES,
    COOLING_OFF_HOURS,
    EXPORT_LIFETIME_DAYS,
    AttestationKind,
    HaltCause,
    Phase,
    RunState,
)

logger = logging.getLogger(__name__)
ADMIN_ROLES = frozenset({Role.ADMIN})
SCOPE_CREATE = "privacy-run-create"
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
BLOCKER_LIST_LIMIT = 100


def queue_purge(run_id: int) -> None:
    """Queue the batch task after commit (tasks imports the engine, which imports this module)."""
    from .tasks import run_purge

    transaction.on_commit(lambda: run_purge.delay(run_id))


def record_step(action, run: PurgeRun, **metadata) -> None:
    """An audit row for a step the system takes."""
    _audit(action, run, actor=None, **metadata)


def _new_ref() -> str:
    bits = secrets.randbits(40)
    return "PG-" + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(8))


def get_run(ref: str, *, lock: bool = False) -> PurgeRun:
    query = PurgeRun.objects.select_for_update() if lock else PurgeRun.objects
    run = query.filter(ref=ref).first()
    if run is None:
        raise errors.not_found()
    return run


def _actor(actor_id: int) -> Account:
    return current_actor(actor_id, roles=ADMIN_ROLES, lock="share")


def _audit(action, run: PurgeRun, *, actor, reason="", source_address=None, **metadata) -> None:
    audit.record(
        action,
        actor=actor if actor is not None else audit.SYSTEM,
        correlation_id=run.correlation_id,
        reason=reason,
        source_address=source_address,
        target=("purge_run", run.ref),
        metadata={"run": run.ref, **metadata},
    )


# --- blockers (plan 5.2) ------------------------------------------------------------------------------------


def blockers(account_ids) -> dict[str, set[int]]:
    """kind -> the account ids among `account_ids` that may not be purged now. `account_ids` may be a list or
    a `values("pk")` queryset.

    An order counts while it awaits payment. A PAID order is not one: nothing moves an order to COMPLETED,
    so counting PAID would block every paying participant for ever."""

    def ids(query, column: str) -> set[int]:
        return set(query.filter(**{f"{column}__in": account_ids}).values_list(column, flat=True))

    found = {
        "OPEN_ACCOMMODATION": ids(
            Occupant.objects.filter(
                released_at__isnull=True, application__state__in=("SUBMITTED", "PAID", "CONFIRMED")
            ),
            "account_id",
        ),
        "OPEN_PAYMENT": payment_hooks.open_payers(account_ids),
        "OPEN_ORDER": ids(RegistrationOrder.objects.filter(state="AWAITING_PAYMENT"), "payer_id"),
        "ACTIVE_HOLD": ids(Hold.objects.filter(state="ACTIVE"), "participant_id"),
        "OPEN_ADJUSTMENT": ids(AdjustmentRequest.objects.filter(state="PENDING_APPROVAL"), "participant_id")
        | ids(ReversalRequest.objects.filter(state="PENDING_APPROVAL"), "participant_id"),
        "OPEN_REDEMPTION": ids(Redemption.objects.filter(state="PENDING"), "participant_id"),
        "OPEN_STAKE": ids(Stake.objects.filter(state="ACTIVE"), "participant_id"),
        "OPEN_CHALLENGE": challenge_hooks.unfinished(account_ids),
        "UNRECOGNISED_FILE_NAME": account_hooks.unrecognised_document_holders(account_ids),
    }
    return {kind: who for kind, who in found.items() if who}


def blocker_report(found: dict[str, set[int]]) -> list[dict]:
    report = []
    for kind, who in sorted(found.items()):
        names = Account.objects.filter(pk__in=who).order_by("pk")[:BLOCKER_LIST_LIMIT]
        report.append(
            {
                "kind": kind,
                "count": len(who),
                "participants": [a.unique_user_id or f"account {a.pk}" for a in names],
            }
        )
    return report


def in_scope(run: PurgeRun):
    return export.population().filter(pk__lte=run.snapshot_max_account_id)


def held_residue() -> list[dict]:
    """What stays for purged accounts because an owner item is open: counts only."""
    return [
        {"item": item, "columns": columns, "count": _held_count(item)}
        for item, columns in sorted(inventory.held_fields().items())
    ]


def _held_count(item: str) -> int:
    from apps.accommodation.models import Application

    purged = Q(personal_data_purged_at__isnull=False)
    people = Account.objects.filter(purged).values("pk")
    if item == "C-9":
        return payment_hooks.held_webhook_bodies(people)
    return (  # ED-C22
        Occupant.objects.filter(account_id__in=people).count()
        + Application.objects.filter(applicant_id__in=people).count()
    )


# --- what the export covers (PG-11) -------------------------------------------------------------------------


def usable_export(run: PurgeRun, now: datetime | None = None) -> dict[int, str] | None:
    """The export's per-person digests, or None when it is deleted, expired, missing or altered."""
    if run.export_deleted_at is not None or run.export_expires_at <= (now or timezone.now()):
        return None
    data = export.read_verified(run.export_name, run.export_sha256)
    return None if data is None else export.digests(data)


def stale_ids(run: PurgeRun, ids, exported: dict[int, str]) -> set[int]:
    """Whose data the export no longer covers: touched since the snapshot, or a row that differs from the
    file (a change saved before the snapshot but committed after it)."""
    found = set(
        Account.objects.filter(pk__in=ids, updated_at__gt=run.export_snapshot_at).values_list("pk", flat=True)
    )
    found |= set(
        HostelRequest.objects.filter(account_id__in=ids, updated_at__gt=run.export_snapshot_at).values_list(
            "account_id", flat=True
        )
    )
    return found | {pk for pk, live in export.live_digests(ids).items() if exported.get(pk) != live}


# --- the dry run --------------------------------------------------------------------------------------------


def preview(*, actor_id: int, correlation_id: uuid.UUID) -> dict:
    """Everything a purge would do, read in one snapshot; the only write is the audit row. No personal value:
    counts and Unique User IDs only."""
    with read_snapshot(), local_timeouts(statement=120):
        people = export.population()
        ids = people.values("pk")
        documents = [n for n in people.exclude(id_document_ref="").values_list("id_document_ref", flat=True)]
        missing = sum(
            1
            for name in documents
            if account_storage.is_generated_name(name)
            and account_storage.id_document_root_present()
            and not account_storage.generated_name_exists(name)
        )
        files: dict[str, dict] = {}
        for stored in [
            *sidequest_hooks.participant_files(ids),
            *challenge_hooks.participant_files(ids),
            # the raw result files: deleted at FINALISE, once every participant they name is purged
            *StoredFile.objects.filter(purpose=FilePurpose.SQ_RESULT, deleted_at__isnull=True),
        ]:
            row = files.setdefault(stored.purpose, {"files": 0, "bytes": 0, "missing": 0})
            row["files"] += 1
            row["bytes"] += stored.size_bytes
            row["missing"] += 0 if file_hooks.bytes_exist(stored.storage_name) else 1
        days = gates.retention_days()
        closed = gates.closed_at()
        due = gates.due_date(closed, days)
        body = {
            "enabled": gates.enabled(),
            "gates": [g.as_dict() for g in gates.evaluate("preview", actor_id=actor_id)],
            "population": people.count(),
            "records": {
                "accounts": people.count(),
                "idempotency_records": idempotency_hooks.count(),
                **notification_hooks.count(ids),
                **accommodation_hooks.count(ids),
                **sidequest_hooks.count(ids),
                **registration_hooks.count(ids),
                **challenge_hooks.count(ids),
            },
            "files": {"id_documents": {"files": len(documents), "missing": missing}, **files},
            "held": held_residue(),
            "blockers": blocker_report(blockers(ids)),
            "due_on": due.isoformat() if due else None,
        }
    with transaction.atomic():
        audit.record(
            AuditAction.PRIVACY_PURGE_PREVIEWED,
            actor=current_actor(actor_id, roles=ADMIN_ROLES),
            correlation_id=correlation_id,
            target=("purge_run", "preview"),
            metadata={
                "population": body["population"],
                "failed_gates": [g["code"] for g in body["gates"] if not g["ok"]],
            },
        )
    return body


# --- attestations (PG-27, C-12) -----------------------------------------------------------------------------


def attest(
    *,
    actor_id: int,
    kind: str,
    reason: str,
    approval_reference: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
    run_ref: str = "",
    revokes: str = "",
) -> Attestation:
    """Record what a named Admin states. Neither kind is ever recorded by code or by the team."""
    institutional = kind == AttestationKind.INSTITUTIONAL_PURGE_APPROVAL
    with transaction.atomic():
        me = _actor(actor_id)
        if run_ref and get_run(run_ref, lock=True).state not in ACTIVE_STATES:
            raise errors.refused("WRONG_STATE", "A statement can only name an active run.")
        row = Attestation.objects.create(
            kind=kind,
            actor=me,
            reason=reason,
            approval_reference=approval_reference if institutional else "",
            correlation_id=correlation_id,
            run_ref=run_ref,
            revokes=revokes,
        )
        revocation = kind == AttestationKind.REVOCATION
        action = AuditAction.PRIVACY_ATTESTATION_RECORDED
        if institutional:
            action = AuditAction.PRIVACY_INSTITUTIONAL_APPROVAL_RECORDED
        elif revocation:
            action = AuditAction.PRIVACY_ATTESTATION_REVOKED
        audit.record(
            action,
            actor=me,
            correlation_id=correlation_id,
            reason=reason,
            source_address=source_address,
            target=("privacy_attestation", str(row.pk)),
            metadata={"kind": kind, "run": run_ref, "revokes": revokes},
        )
        emails.notify(
            "REVOKE" if revocation else "ATTEST", actor_id=me.pk, run_id=0, correlation_id=correlation_id
        )
    row.refresh_from_db()
    return row


# --- create, download, cancel -------------------------------------------------------------------------------


def create(
    *, actor_id: int, reason: str, key: str, correlation_id: uuid.UUID, source_address: str | None = None
) -> tuple[PurgeRun, bool]:
    """Write the export and the run (state EXPORTED). Returns (run, replayed)."""
    digest = records.request_hash({"reason": reason})

    def earlier() -> PurgeRun | None:
        found = records.lookup(account_id=actor_id, scope=SCOPE_CREATE, key=key)
        if found is None:
            return None
        if found.request_hash != digest:
            raise errors.refused("IDEMPOTENCY_CONFLICT", "This key was used with a different request.")
        return get_run(found.resource_ref)

    with transaction.atomic():
        _actor(actor_id)
        replay = earlier()
        if replay is not None:
            if not gates.enabled():
                raise errors.refused("PURGE_DISABLED", gates.MESSAGES["PURGE_DISABLED"])
            return replay, True
        gates.require("create", actor_id=actor_id, lock=True)
        _require_no_blockers()

    ref = _new_ref()
    snapshot_at = timezone.now()  # anything changed after this instant makes the export stale (PG-11)
    with read_snapshot(), local_timeouts(statement=120):
        max_id = Account.objects.aggregate(top=Max("pk"))["top"] or 0
        data, rows = export.build(run_ref=ref, snapshot_at=snapshot_at, max_account_id=max_id)
    name = export.write(data)
    try:
        with transaction.atomic():
            me = _actor(actor_id)
            gates.require("create", actor_id=me.pk, lock=True)
            run = PurgeRun.objects.create(
                ref=ref,
                state=RunState.EXPORTED,
                snapshot_max_account_id=max_id,
                reason=reason,
                created_by=me,
                correlation_id=correlation_id,
                export_name=name,
                export_sha256=hashlib.sha256(data).hexdigest(),
                export_bytes=len(data),
                export_rows=rows,
                export_snapshot_at=snapshot_at,
                export_expires_at=snapshot_at + timedelta(days=EXPORT_LIFETIME_DAYS),
            )
            record = records.claim(
                account_id=me.pk, scope=SCOPE_CREATE, key=key, request_hash=digest, resource_ref=ref
            )
            records.complete(record, status_code=201, response={"ref": ref})
            _audit(
                AuditAction.PRIVACY_EXPORT_CREATED,
                run,
                actor=me,
                reason=reason,
                source_address=source_address,
                rows=rows,
                bytes=len(data),
            )
            emails.notify("EXPORT", actor_id=me.pk, run_id=run.pk, correlation_id=correlation_id)
    except IntegrityError as exc:
        export.delete(name)
        if constraint_name(exc) == "privacy_run_one_active":
            raise errors.refused("RUN_ACTIVE", gates.MESSAGES["RUN_ACTIVE"]) from exc
        raise
    except BaseException:
        export.delete(name)
        raise
    return run, False


def _require_no_blockers() -> None:
    found = blockers(export.population().values("pk"))
    if found:
        raise errors.refused(
            "BLOCKERS",
            "Some participants still have open business.",
            extra={"blockers": blocker_report(found)},
        )


def download(*, actor_id: int, ref: str, source_address: str | None = None) -> bytes:
    with transaction.atomic():
        me = _actor(actor_id)
        run = get_run(ref, lock=True)
        gates.require("download", run=run)
        if run.export_deleted_at is not None or run.export_expires_at <= timezone.now():
            raise errors.export_expired()
        data = export.read_verified(run.export_name, run.export_sha256)
        if data is None:
            raise errors.refused("NO_EXPORT", "The export file is missing or has changed.")
        _audit(AuditAction.PRIVACY_EXPORT_DOWNLOADED, run, actor=me, source_address=source_address)
        emails.notify("GOT", actor_id=me.pk, run_id=run.pk, correlation_id=run.correlation_id)
    return data


def _delete_export(run: PurgeRun, *, actor) -> None:
    """Inside the caller's transaction, after its other writes: record, then remove the file."""
    if run.export_deleted_at is not None:
        return
    run.export_deleted_at = timezone.now()
    run.save(update_fields=["export_deleted_at"])
    existed = export.read_verified(run.export_name, run.export_sha256) is not None
    _audit(AuditAction.PRIVACY_EXPORT_DELETED, run, actor=actor, already_absent=not existed)
    export.delete(run.export_name)


def cancel(*, actor_id: int, ref: str, reason: str, source_address: str | None = None) -> PurgeRun:
    """EXPORTED or COOLING_OFF only. Always allowed, the kill switch notwithstanding."""
    with transaction.atomic():
        me = _actor(actor_id)
        run = get_run(ref, lock=True)
        if run.state == RunState.CANCELLED:
            return run
        if run.state not in (RunState.EXPORTED, RunState.COOLING_OFF):
            raise errors.refused("WRONG_STATE", "A purge that has begun or halted cannot be cancelled.")
        run.state, run.ended_by, run.ended_at = RunState.CANCELLED, me, timezone.now()
        run.save(update_fields=["state", "ended_by", "ended_at"])
        _audit(
            AuditAction.PRIVACY_PURGE_CANCELLED,
            run,
            actor=me,
            reason=reason,
            source_address=source_address,
        )
        emails.notify("CANCEL", actor_id=me.pk, run_id=run.pk, correlation_id=run.correlation_id)
        _delete_export(run, actor=me)
    return run


# --- start, halt, resume, close -----------------------------------------------------------------------------


def _with_password(actor_id: int, ref: str, password: str, source_address, operation):
    """Run `operation(run, me)` under the locks after re-checking the Admin's password (throttled like a
    login). A wrong password is audited and told to the other Admin."""
    reservations = throttles.Reservations()
    wrong, result = False, None
    try:
        reservations.reserve(
            throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ACCOUNT), f"privacy-start:{actor_id}"
        )
        with transaction.atomic():
            me = _actor(actor_id)
            run = get_run(ref, lock=True)
            if not me.check_password(password):
                wrong = True
                reservations.keep()
                _audit(
                    AuditAction.PRIVACY_PURGE_PASSWORD_REFUSED,
                    run,
                    actor=me,
                    source_address=source_address,
                )
                emails.notify("PWFAIL", actor_id=me.pk, run_id=run.pk, correlation_id=run.correlation_id)
            else:
                result = operation(run, me)
    finally:
        reservations.refund()
    if wrong:
        raise errors.refused("PASSWORD_INVALID", "The password is wrong.", status=403)
    return run, result


def start(
    *,
    actor_id: int,
    ref: str,
    confirmation: str,
    expected_participants: int,
    password: str,
    source_address: str | None = None,
) -> PurgeRun:
    """Begin the cooling-off (PG-23). Nothing is purged here."""
    run, _ = _with_password(
        actor_id,
        ref,
        password,
        source_address,
        lambda run, me: _start(run, me, confirmation, expected_participants, source_address),
    )
    return run


def _start(run, me, confirmation, expected_participants, source_address) -> None:
    if run.state == RunState.COOLING_OFF and run.started_by_id == me.pk:
        return  # idempotent on the target state
    if run.state != RunState.EXPORTED:
        raise errors.refused("WRONG_STATE", "This run cannot be started.")
    if confirmation != f"PURGE {run.ref}":
        raise errors.invalid("confirmation", f'Type "PURGE {run.ref}" to confirm.', "CONFIRMATION_MISMATCH")
    gates.require("start", run=run, actor_id=me.pk, lock=True)
    current = in_scope(run).count()
    if expected_participants != current:
        raise errors.refused("STALE_COUNT", "The number of participants changed.", extra={"current": current})
    exported = usable_export(run)
    if exported is None:
        raise errors.refused("NO_EXPORT", "There is no usable export for this run.")
    changed = len(stale_ids(run, list(in_scope(run).values_list("pk", flat=True)), exported))
    if changed:
        raise errors.refused(
            "EXPORT_STALE", "Records changed after the export. Create a new run.", extra={"count": changed}
        )
    _require_no_blockers()
    now = timezone.now()
    run.state = RunState.COOLING_OFF
    run.started_by, run.started_at = me, now
    run.purge_not_before = now + timedelta(hours=COOLING_OFF_HOURS)
    run.retention_days_at_start = gates.retention_days()
    run.reconciliation_closed_at = gates.closed_at()
    run.save()
    _audit(
        AuditAction.PRIVACY_PURGE_STARTED,
        run,
        actor=me,
        source_address=source_address,
        participants=current,
        purge_not_before=run.purge_not_before.isoformat(),
    )
    emails.notify("START", actor_id=me.pk, run_id=run.pk, correlation_id=run.correlation_id)


def halt_locked(
    run: PurgeRun,
    *,
    cause: str,
    code: str = "",
    actor=None,
    reason="",
    detail=None,
    source_address: str | None = None,
) -> None:
    """Halt a run whose row the caller holds (G0)."""
    run.state = RunState.HALTED
    run.halt_cause, run.halt_code = cause, code
    run.halted_by, run.halted_at = actor, timezone.now()
    if detail is not None:
        run.skipped = detail
    run.save()
    _audit(
        AuditAction.PRIVACY_PURGE_HALTED,
        run,
        actor=actor,
        reason=reason,
        source_address=source_address,
        cause=cause,
        code=code,
    )
    emails.notify(
        "HALT", actor_id=actor.pk if actor else None, run_id=run.pk, correlation_id=run.correlation_id
    )


def halt(*, actor_id: int, ref: str, reason: str, source_address: str | None = None) -> PurgeRun:
    """Any active Admin, the starter included. Waits on G0, so no batch commits after this one commits."""
    with transaction.atomic():
        me = _actor(actor_id)
        run = get_run(ref, lock=True)
        if run.state == RunState.HALTED:
            return run
        if run.state not in (RunState.COOLING_OFF, RunState.PURGING):
            raise errors.refused("WRONG_STATE", "Only a cooling-off or running purge can be halted.")
        halt_locked(run, cause=HaltCause.ADMIN, actor=me, reason=reason, source_address=source_address)
    return run


def resume(
    *, actor_id: int, ref: str, reason: str, password: str, source_address: str | None = None
) -> PurgeRun:
    """Only an active Admin OTHER than the starter (PG-24), who re-enters their password."""
    run, no_export = _with_password(
        actor_id, ref, password, source_address, lambda run, me: _resume(run, me, reason, source_address)
    )
    if no_export:
        raise errors.refused("NO_EXPORT", "There is no usable export for this run. Close it.")
    return run


def _resume(run, me, reason, source_address) -> bool:
    """True when the run stays halted for want of a usable export (that halt must commit)."""
    if run.started_by_id == me.pk:
        raise errors.refused("RESUME_NEEDS_OTHER_ADMIN", "The other Admin must resume this run.")
    if run.state in (RunState.COOLING_OFF, RunState.PURGING) and run.resumed_by_id == me.pk:
        return False
    if run.state != RunState.HALTED:
        raise errors.refused("WRONG_STATE", "Only a halted run can be resumed.")
    if in_scope(run).exists() and usable_export(run) is None:
        halt_locked(run, cause=HaltCause.NO_EXPORT, actor=me, reason=reason, source_address=source_address)
        return True
    gates.require("resume", run=run, actor_id=me.pk, lock=True)
    now = timezone.now()
    run.resumed_by, run.resumed_at = me, now
    run.halt_cause, run.halt_code, run.skipped = "", "", {}
    run.phase, run.cursor, run.pass_no, run.pass_purged = Phase.ACCOUNTS, 0, 1, 0
    run.error_count = 0
    if run.purge_begun_at is None:
        run.state = RunState.COOLING_OFF
        run.purge_not_before = now + timedelta(hours=COOLING_OFF_HOURS)
    else:
        run.state, run.heartbeat_at = RunState.PURGING, now
        queue_purge(run.pk)
    run.save()
    _audit(AuditAction.PRIVACY_PURGE_RESUMED, run, actor=me, reason=reason, source_address=source_address)
    emails.notify("RESUME", actor_id=me.pk, run_id=run.pk, correlation_id=run.correlation_id)
    return False


def close(*, actor_id: int, ref: str, reason: str, source_address: str | None = None) -> PurgeRun:
    """A halted run is abandoned; a new run covers the rest."""
    with transaction.atomic():
        me = _actor(actor_id)
        run = get_run(ref, lock=True)
        if run.state == RunState.CLOSED_INCOMPLETE:
            return run
        if run.state != RunState.HALTED:
            raise errors.refused("WRONG_STATE", "Only a halted run can be closed.")
        run.state, run.ended_by, run.ended_at = RunState.CLOSED_INCOMPLETE, me, timezone.now()
        run.save(update_fields=["state", "ended_by", "ended_at"])
        _audit(
            AuditAction.PRIVACY_PURGE_CLOSED,
            run,
            actor=me,
            reason=reason,
            source_address=source_address,
            purged=run.purged_count,
        )
        emails.notify("CLOSE", actor_id=me.pk, run_id=run.pk, correlation_id=run.correlation_id)
    return run


# --- export expiry (PG-9) -----------------------------------------------------------------------------------


def delete_expired_exports(*, now: datetime | None = None) -> int:
    """Delete every export 30 days old. This runs whatever the kill switch says: it only removes a copy of
    personal data, and switching the purge off must not keep that copy alive."""
    now = now or timezone.now()
    deleted = 0
    due = PurgeRun.objects.filter(export_deleted_at__isnull=True, export_expires_at__lte=now)
    for pk in list(due.values_list("pk", flat=True)):
        try:
            with transaction.atomic():
                run = PurgeRun.objects.select_for_update().get(pk=pk)
                if run.export_deleted_at is None:
                    _delete_export(run, actor=None)
                    deleted += 1
        except Exception:  # noqa: BLE001  (logged by id only, PG-21)
            logger.error("Privacy export expiry failed for run id %s.", pk)
    known = set(PurgeRun.objects.filter(export_deleted_at__isnull=True).values_list("export_name", flat=True))
    for name in export.stray_names(known=known, older_than=now - timedelta(hours=1)):
        export.delete(name)
        logger.warning("Privacy export expiry removed an export file that no run names.")
    return deleted
