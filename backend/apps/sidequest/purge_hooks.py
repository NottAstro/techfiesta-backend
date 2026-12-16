"""The SideQuest side of the purge: the external handle row, and which stored files are ABOUT a participant.

A participant's files are reached through the record that names them: a Mystery photo through its attempt (or
its uploader, who is the participant), evidence through `AttemptNote.attempt.participant`. Evidence is NEVER
selected by `owner_account`: its uploader is staff. Raw result files (SQ_RESULT) cover whole sessions and are
HELD (C-8); attempts, result rows and staff text are immutable and HELD or kept."""

from __future__ import annotations

from django.db.models import Q

from apps.files.models import FilePurpose, StoredFile

from .models import Attempt, AttemptNote, ExternalHandle, ResultRow


def participant_files(account_ids):
    """Undeleted stored files about these participants."""
    photos = Attempt.objects.filter(participant_id__in=account_ids, mystery_photo__isnull=False)
    evidence = AttemptNote.objects.filter(attempt__participant_id__in=account_ids, stored_file__isnull=False)
    return StoredFile.objects.filter(
        Q(purpose=FilePurpose.MYSTERY_PHOTO)
        & (Q(pk__in=photos.values("mystery_photo_id")) | Q(owner_account_id__in=account_ids))
        | Q(purpose=FilePurpose.SQ_EVIDENCE, pk__in=evidence.values("stored_file_id")),
        deleted_at__isnull=True,
    ).order_by("pk")


def has_residue(account_id: int) -> bool:
    return (
        ExternalHandle.objects.filter(participant_id=account_id).exists()
        or participant_files([account_id]).exists()
    )


def purge_handle(account_id: int) -> dict[str, int]:
    return {"external_handles": ExternalHandle.objects.filter(participant_id=account_id).delete()[0]}


def held_counts() -> dict[str, int]:
    """Counts only, of what stays for a purged account because an owner item is open (C-8, C-10)."""
    purged = Q(participant__personal_data_purged_at__isnull=False)
    rows = ResultRow.objects.filter(attempt__participant__personal_data_purged_at__isnull=False)
    return {
        "attempt_external_handle": Attempt.objects.filter(purged).exclude(external_handle="").count(),
        "result_rows": rows.count(),
        "result_files": StoredFile.objects.filter(
            purpose=FilePurpose.SQ_RESULT, deleted_at__isnull=True
        ).count(),
    }


def count(account_ids) -> dict[str, int]:
    return {"external_handle": ExternalHandle.objects.filter(participant_id__in=account_ids).count()}
