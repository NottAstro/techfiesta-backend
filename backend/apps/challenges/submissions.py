"""Challenge evidence: the one submission, a reviewer's view of it, and the orphan cleanup (slice 4.9c, plan
sections 5.4 and 8; FR-CHL-22; CL-16, CL-22, CL-24). The files are checked and re-serialised by `evidence.py`
before any transaction; the bytes live in private storage and no participant route reads them back."""

from __future__ import annotations

import io
import logging
import uuid
from datetime import datetime, timedelta

from django.db import transaction

from apps.accounts.models import Account, AccountState, Role
from apps.accounts.purge_hooks import refuse_if_purged
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.content.images import Checked
from apps.core.errors import ErrorCode
from apps.events.scope import lock_actor
from apps.files import service as files
from apps.files.models import FilePurpose, StoredFile
from apps.ledger import locks as account_locks
from apps.sidequest import clock
from apps.sidequest.errors import InvariantBreach, coded, conflict, not_found

from . import lifecycle, refs, verification
from .models import AssignmentState as S
from .models import ChallengeAssignment, ChallengeEvidence, VerificationMethod

logger = logging.getLogger(__name__)

ORPHAN_MAX_AGE = timedelta(hours=24)
ORPHAN_BATCH = 500
NO_FILE = "There is no such evidence file."


def submit(
    *,
    account: Account,
    ref: str,
    checked: tuple[Checked, ...],
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ChallengeAssignment:
    """COMPLETION_PENDING to UNDER_REVIEW with 1 to 3 files, once. Lock order G1 participant, G12
    assignment."""
    found = None
    if refs.ASSIGNMENT_PATTERN.fullmatch(ref):
        found = (
            ChallengeAssignment.objects.filter(ref=ref, participant_id=account.pk)
            .values_list("pk", flat=True)
            .first()
        )
    if found is None:  # another participant's reference and an unknown one answer alike
        raise not_found("There is no such challenge.")
    stored: list[StoredFile] = []
    try:
        with transaction.atomic():
            account_locks.lock_accounts({account.pk: account_locks.SHARE}, skip_locked=False)
            me = Account.objects.get(pk=account.pk)
            refuse_if_purged(me)  # 4.15b L-1: read under the lock; a purge keeps the account state
            if me.state != AccountState.ACTIVE:
                raise coded(ErrorCode.ACCOUNT_NOT_ACTIVE, "Your account is not active.", status=403)
            assignment = lifecycle.lock_for_update(found)
            now = clock.instant()
            _accepts_evidence(assignment, now)
            for position, item in enumerate(checked, start=1):
                kept = files.store(
                    FilePurpose.CHALLENGE_EVIDENCE,
                    io.BytesIO(item.data),
                    detected_type=item.ext,
                    owner=me,
                )
                stored.append(kept)
                ChallengeEvidence.objects.create(assignment=assignment, stored_file=kept, position=position)
            previous = lifecycle.move(
                assignment, S.UNDER_REVIEW, evidence_ref=refs.draw("CE"), evidence_submitted_at=now
            )
            lifecycle.record(
                AuditAction.CHALLENGE_EVIDENCE_SUBMITTED,
                assignment,
                actor=me,
                participant=me,
                correlation_id=correlation_id,
                previous=previous,
                source_address=source_address,
                evidence_ref=assignment.evidence_ref,
                files=[{"ref": kept.ref, "sha256": kept.sha256} for kept in stored],
            )
    except BaseException:
        for kept in stored:
            files.discard(kept.storage_name)
        raise
    return assignment


def _accepts_evidence(assignment: ChallengeAssignment, now: datetime) -> None:
    method = assignment.terms_snapshot["verification_method"]
    if method != VerificationMethod.EVIDENCE_REVIEWED:
        raise conflict("state", "This challenge takes no evidence.", reason="NO_EVIDENCE_NEEDED")
    if assignment.state == S.PAYMENT_PENDING:
        raise conflict("state", "Complete the payment first.", reason="CONDITIONS_UNMET")
    if assignment.state != S.COMPLETION_PENDING:
        raise coded(ErrorCode.CHALLENGE_ALREADY_RESOLVED, "Evidence can no longer be sent.")
    if now >= assignment.completion_deadline:
        raise coded(ErrorCode.CHALLENGE_DEADLINE_PASSED, "The deadline for this challenge has passed.")


def view(
    *,
    actor: Account,
    ref: str,
    file_ref: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> tuple[StoredFile, bytes]:
    """The verified bytes for someone who may review this challenge, with the view audited (CL-24)."""
    found = None
    if refs.ASSIGNMENT_PATTERN.fullmatch(ref):
        found = (
            ChallengeEvidence.objects.select_related("assignment__participant", "stored_file")
            .filter(assignment__ref=ref, stored_file__ref=file_ref)
            .first()
        )
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=verification.VERIFIER_ROLES)
        if found is None:
            raise not_found(NO_FILE)
        assignment, stored = found.assignment, found.stored_file
        if not verification.may_review(me, assignment.terms_snapshot, now=clock.instant()):
            raise not_found(NO_FILE)  # outside their grants it reads like unknown
        if stored.deleted_at is not None:
            raise not_found("This evidence file has been removed.")
        try:
            data = files.read_verified(stored)
        except (files.FileIntegrityError, OSError):
            raise InvariantBreach("A stored evidence file does not match its record.") from None
        audit.record(
            AuditAction.CHALLENGE_EVIDENCE_VIEWED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            participant=assignment.participant if assignment.participant.role == Role.PARTICIPANT else None,
            target=("stored_file", stored.ref),
            metadata={"assignment_ref": assignment.ref, "sha256": stored.sha256},
        )
    return stored, data


def cleanup_orphans(*, now: datetime | None = None, limit: int = ORPHAN_BATCH) -> int:
    """`CHALLENGE_EVIDENCE` rows with no submission after 24 hours: `deleted_at` once, then the bytes."""
    now = now or clock.instant()
    referenced = ChallengeEvidence.objects.values("stored_file_id")
    candidates = list(
        StoredFile.objects.filter(
            purpose=FilePurpose.CHALLENGE_EVIDENCE,
            deleted_at__isnull=True,
            created_at__lte=now - ORPHAN_MAX_AGE,
        )
        .exclude(pk__in=referenced)
        .order_by("id")
        .values_list("id", flat=True)[:limit]
    )
    removed = 0
    for stored_id in candidates:
        try:
            with transaction.atomic():
                stored = StoredFile.objects.select_for_update(skip_locked=True).filter(pk=stored_id).first()
                if stored is None or stored.deleted_at is not None:
                    continue
                if ChallengeEvidence.objects.filter(stored_file_id=stored.pk).exists():
                    continue
                stored.deleted_at = now
                stored.save(update_fields=["deleted_at"])
            files.discard(stored.storage_name)
            removed += 1
        except Exception:  # noqa: BLE001  (one bad file must not starve others)
            logger.error("Challenge orphan evidence cleanup failed for stored_file %s.", stored_id)
    return removed
