"""The challenges side of the personal-data purge (4.15b): the evidence files about a participant, and the
challenges that are not finished yet.

The bytes of a participant's evidence are deleted; every row stays (assignment, trigger, condition signal and
the append-only evidence rows name internal ids, the reviewer and frozen terms). The reviewer's free-text
reason is cleared. A file is reached through the
assignment that names it, and through its uploader, who is the participant (a submission that crashed leaves
no `ChallengeEvidence` row)."""

from __future__ import annotations

from django.db.models import Q

from apps.accounts.models import AccountState
from apps.files.models import FilePurpose, StoredFile

from .models import ACCEPTED_OPEN_STATES, AssignmentState, ChallengeAssignment, ChallengeEvidence


def participant_files(account_ids):
    """Undeleted evidence files about these participants."""
    named = ChallengeEvidence.objects.filter(assignment__participant_id__in=account_ids)
    return StoredFile.objects.filter(
        Q(pk__in=named.values("stored_file_id")) | Q(owner_account_id__in=account_ids),
        purpose=FilePurpose.CHALLENGE_EVIDENCE,
        deleted_at__isnull=True,
    ).order_by("pk")


def _reasoned(account_ids):
    mine = ChallengeAssignment.objects.filter(participant_id__in=account_ids)
    return mine.exclude(verification_reason="")


def clear_reasons(account_id: int) -> int:
    """The reviewer's free text (owner decision 33), after the account is marked purged. The database permits
    only this change, only inside a purge transaction (privacy.0003)."""
    return _reasoned([account_id]).update(verification_reason="")


def count(account_ids) -> dict[str, int]:
    return {"challenge_reason": _reasoned(account_ids).count()}


def has_residue(account_id: int) -> bool:
    return participant_files([account_id]).exists() or _reasoned([account_id]).exists()


def unfinished(account_ids) -> set[int]:
    """Who still has an accepted challenge without an outcome: open, waiting for a review, or completed with a
    reward the worker can still post. An offer not accepted expires by itself and owes nothing. A completed
    challenge of an account that is not active is not counted: its reward cannot be posted, so it would block
    for ever."""
    mine = ChallengeAssignment.objects.filter(participant_id__in=account_ids)
    found = mine.filter(
        Q(state__in=(*ACCEPTED_OPEN_STATES, AssignmentState.UNDER_REVIEW))
        | Q(state=AssignmentState.COMPLETED, participant__state=AccountState.ACTIVE)
    )
    return set(found.values_list("participant_id", flat=True))
