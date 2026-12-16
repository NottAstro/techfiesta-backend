"""SideQuest evidence attachments (4.8c C.5, AT-SEC-06, SC-2).

Stores original JPG, PNG or PDF bytes unmodified inside `PRIVATE_MEDIA_ROOT/SQ_EVIDENCE/<uuid>.<ext>`,
sniffed by file signature (`apps.accounts.storage.detect_type`), max `evidence_max_bytes`, max 3 files per
flag or note. Served only to `VIEW_EVIDENCE` holders as a safe attachment, every view audited.
Unreferenced evidence files older than 24 h are cleaned up by the scheduled retention task.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Account
from apps.accounts.passwords import participant_of
from apps.accounts.storage import detect_type
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events.scope import lock_actor
from apps.files import service as files
from apps.files.models import FilePurpose, StoredFile

from . import clock, errors, scope
from . import validation as v
from .models import AttemptNote

logger = logging.getLogger(__name__)
MAX_EVIDENCE_FILES = 3
ORPHAN_MAX_AGE = timedelta(hours=24)
ORPHAN_BATCH = 200


def discard_stored(stored: list[StoredFile]) -> None:
    """Remove uploaded bytes from disk when a surrounding atomic block fails or rolls back."""
    for sf in stored:
        files.discard(sf.storage_name)


def store_uploads(
    uploaded_files: list | tuple,
    *,
    owner: Account,
    max_bytes: int,
    into: list[StoredFile] | None = None,
) -> list[StoredFile]:
    """Validate signature/size and store 0..3 evidence files inside an active transaction, discarding disk
    bytes on error so failed flag/note requests leave no orphans behind."""
    if len(uploaded_files) > MAX_EVIDENCE_FILES:
        raise errors.evidence_limit()
    stored: list[StoredFile] = into if into is not None else []
    try:
        for upload in uploaded_files:
            if upload.size == 0:
                raise errors.evidence_refused("The evidence file is empty.")
            if upload.size > max_bytes:
                raise errors.evidence_too_large(max_bytes)
            upload.seek(0)
            detected = detect_type(upload.read(16))
            upload.seek(0)
            if detected is None:
                raise errors.evidence_refused("Upload a JPEG, PNG or PDF file.")
            sf = files.store(
                FilePurpose.SQ_EVIDENCE,
                upload.file,
                detected_type=detected,
                owner=owner,
            )
            stored.append(sf)
    except BaseException:
        discard_stored(stored)
        stored.clear()
        raise
    return stored


def serve_evidence(
    *,
    actor_id: int,
    stored_ref: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> tuple[StoredFile, bytes]:
    """Read verified evidence (or Mystery photo) bytes for a `VIEW_EVIDENCE` holder
    and audit the view (SC-2)."""
    from .models import Attempt

    v.stored_file_ref_or_404(stored_ref)
    sf = StoredFile.objects.filter(
        ref=stored_ref, purpose__in=(FilePurpose.SQ_EVIDENCE, FilePurpose.MYSTERY_PHOTO)
    ).first()
    if sf is None:
        raise errors.not_found("There is no such evidence file.")
    if sf.purpose == FilePurpose.SQ_EVIDENCE:
        note = (
            AttemptNote.objects.select_related("attempt__event", "attempt__participant")
            .filter(stored_file=sf)
            .first()
        )
        attempt = note.attempt if note is not None else None
    else:
        attempt = Attempt.objects.select_related("event", "participant").filter(mystery_photo=sf).first()
    if attempt is None:
        raise errors.not_found("There is no such evidence file.")
    with transaction.atomic():
        me = lock_actor(actor_id, roles=scope.EVIDENCE_VIEW_ROLES)
        perm = scope.require_evidence_viewer(me, attempt.event, now=clock.instant())
        if sf.deleted_at is not None:
            raise errors.not_found("This evidence file has been removed.")
        try:
            data = files.read_verified(sf)
        except (files.FileIntegrityError, OSError):
            raise errors.InvariantBreach("A stored evidence file does not match its record.") from None
        audit.record(
            AuditAction.SIDEQUEST_EVIDENCE_VIEWED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            participant=participant_of(attempt.participant),
            event_ref=attempt.event.ref,
            actor_permission=perm,
            target=("stored_file", sf.ref),
            metadata={
                "stored_file_ref": sf.ref,
                "attempt_ref": attempt.ref,
                "sha256": sf.sha256,
            },
        )
    return sf, data


def cleanup_orphan_evidence(
    *,
    now: datetime | None = None,
    max_age: timedelta = ORPHAN_MAX_AGE,
    limit: int = ORPHAN_BATCH,
) -> int:
    """Remove unreferenced `SQ_EVIDENCE` files older than 24 h (plan C.5), marking `deleted_at` once."""
    now = now or timezone.now()
    cutoff = now - max_age
    referenced = AttemptNote.objects.filter(stored_file__isnull=False).values("stored_file_id")
    candidate_ids = list(
        StoredFile.objects.filter(
            purpose=FilePurpose.SQ_EVIDENCE,
            deleted_at__isnull=True,
            created_at__lte=cutoff,
        )
        .exclude(pk__in=referenced)
        .order_by("id")
        .values_list("id", flat=True)[:limit]
    )
    removed = 0
    for sf_id in candidate_ids:
        try:
            with transaction.atomic():
                sf = StoredFile.objects.select_for_update(skip_locked=True).filter(pk=sf_id).first()
                if (
                    sf is None
                    or sf.deleted_at is not None
                    or AttemptNote.objects.filter(stored_file_id=sf.pk).exists()
                ):
                    continue
                sf.deleted_at = now
                sf.save(update_fields=["deleted_at"])
                storage_name = sf.storage_name
            files.discard(storage_name)
            removed += 1
        except Exception:  # noqa: BLE001  (one bad file must not starve others)
            logger.error("SideQuest orphan evidence cleanup failed for stored_file %s", sf_id)
    return removed
