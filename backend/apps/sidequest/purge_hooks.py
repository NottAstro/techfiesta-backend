"""The SideQuest side of the purge: the external handle row, and which stored files are ABOUT a participant.

A participant's files are reached through the record that names them: a Mystery photo through its attempt (or
its uploader, who is the participant), evidence through `AttemptNote.attempt.participant`. Evidence is NEVER
selected by `owner_account`: its uploader is staff.

Owner decisions 30 and 31 (17 December 2026): the handle copied on an attempt, the ids in result rows, and the
raw result files (with their file names) are cleared. The database permits exactly these changes, only for a
purged participant and only inside a purge transaction (privacy.0003). A raw result file covers a whole
session, so it goes only when no row of it names a participant who is not purged; FINALISE does that."""

from __future__ import annotations

from django.db import connection
from django.db.models import Q

from apps.files.models import FilePurpose, StoredFile

from .models import Attempt, AttemptNote, ExternalHandle, ResultFile, ResultRow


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


def _named_rows():
    return ResultRow.objects.exclude(unique_user_id="", sap_id="", handle="")


def has_residue(account_id: int) -> bool:
    return (
        ExternalHandle.objects.filter(participant_id=account_id).exists()
        or participant_files([account_id]).exists()
        or Attempt.objects.filter(participant_id=account_id).exclude(external_handle="").exists()
        or _named_rows().filter(attempt__participant_id=account_id).exists()
    )


def purge_handle(account_id: int) -> dict[str, int]:
    return {"external_handles": ExternalHandle.objects.filter(participant_id=account_id).delete()[0]}


def clear_identifiers(account_id: int, *, unique_user_id: str | None, sap_id: str | None) -> dict[str, int]:
    """After the account is marked purged: its attempts' handles, the ids in its result rows, and the ids in
    rows matched to no attempt that carry this person's ids."""
    attempts = Attempt.objects.filter(participant_id=account_id).exclude(external_handle="")
    mine = Q(attempt__participant_id=account_id)
    if unique_user_id:
        mine |= Q(attempt__isnull=True, unique_user_id=unique_user_id)
    if sap_id:
        mine |= Q(attempt__isnull=True, sap_id=sap_id)
    return {
        "attempt_handles": attempts.update(external_handle=""),
        "result_rows": _clear(_named_rows().filter(mine)),
    }


def _clear(rows) -> int:
    return rows.update(unique_user_id="", sap_id="", handle="")


def clear_unclaimed_rows() -> int:
    """FINALISE: every id left in a row that names no unpurged participant (unmatched and rejected rows)."""
    unpurged = Q(attempt__isnull=False, attempt__participant__personal_data_purged_at__isnull=True)
    return _clear(_named_rows().exclude(unpurged))


def result_files():
    """Raw result files that name no unpurged participant."""
    named = ResultRow.objects.filter(
        attempt__isnull=False, attempt__participant__personal_data_purged_at__isnull=True
    )
    return (
        StoredFile.objects.filter(purpose=FilePurpose.SQ_RESULT, deleted_at__isnull=True)
        .exclude(
            pk__in=ResultFile.objects.filter(pk__in=named.values("result_file_id")).values("stored_file_id")
        )
        .order_by("pk")
    )


def clear_file_names(stored_ids: list[int]) -> None:
    """The result-file table takes no UPDATE from the application role: its one permitted change is made by
    the database function."""
    ids = list(ResultFile.objects.filter(stored_file_id__in=stored_ids).values_list("pk", flat=True))
    with connection.cursor() as cursor:
        for pk in ids:
            cursor.execute("SELECT privacy_purge_result_file(%s)", [pk])


def count(account_ids) -> dict[str, int]:
    return {
        "external_handle": ExternalHandle.objects.filter(participant_id__in=account_ids).count(),
        "attempt_handle": Attempt.objects.filter(participant_id__in=account_ids)
        .exclude(external_handle="")
        .count(),
        "result_row_ids": _named_rows().filter(attempt__participant_id__in=account_ids).count(),
    }
