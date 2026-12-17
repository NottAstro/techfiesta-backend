"""Read-only consistency checks (slice 4.9c, plan section 7; check I-1 of close-out since 4.14c): every
challenge reward and every acceptance fee belongs to exactly the assignment that records it and back, for the
amount its frozen terms say; evidence records agree both ways; and every evidence file is the one submitted.

`hash_files=False` leaves out the file bytes (database checks only), which is what close-out runs."""

from __future__ import annotations

from apps.core.db.snapshot import read_snapshot
from apps.files import service as files
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType

from . import lifecycle
from .models import ChallengeAssignment, ChallengeEvidence

# word, ledger type, the assignment's entry column, the frozen term that fixes the amount
ENTRIES = (
    ("reward", EntryType.CHALLENGE_REWARD, "reward_entry_id", "reward_coins"),
    ("fee", EntryType.CHALLENGE_ACCEPT_FEE, "acceptance_fee_entry_id", "acceptance_fee"),
)


def problems(*, hash_files: bool = True) -> list[str]:
    """One line per fault, references only."""
    found: list[str] = []
    with read_snapshot():
        for entry in ENTRIES:
            found.extend(_entry_problems(*entry))
        found.extend(_evidence_record_problems())
    if hash_files:
        found.extend(_evidence_file_problems())
    return found


def _entry_problems(word: str, entry_type: EntryType, column: str, term: str) -> list[str]:
    found: list[str] = []
    recorded = {
        entry_id: (str(pk), ref, participant, terms.get(term))
        for entry_id, pk, ref, participant, terms in ChallengeAssignment.objects.filter(
            **{f"{column}__isnull": False}
        )
        .values_list(column, "pk", "ref", "participant_id", "terms_snapshot")
        .iterator()
    }
    entries = LedgerEntry.objects.filter(type=entry_type, source_type=lifecycle.SOURCE_TYPE)
    seen = set()
    for pk, ref, source_id, participant, amount in entries.values_list(
        "pk", "ref", "source_id", "participant_id", "amount"
    ).iterator():
        seen.add(pk)
        own = recorded.get(pk)
        if own is None or own[0] != source_id:
            found.append(f"{word} entry {ref} has no assignment of its own that records it")
        elif (participant, amount) != own[2:]:
            found.append(f"{word} entry {ref} differs from the terms of {own[1]}")
    found.extend(
        f"assignment {ref} records a {word} entry that does not exist"
        for pk, (_, ref, _, _) in recorded.items()
        if pk not in seen
    )
    return found


def _evidence_record_problems() -> list[str]:
    without_files = (
        ChallengeAssignment.objects.filter(evidence_ref__isnull=False)
        .exclude(pk__in=ChallengeEvidence.objects.values("assignment_id"))
        .values_list("ref", flat=True)
    )
    without_ref = ChallengeAssignment.objects.filter(
        evidence_ref__isnull=True, pk__in=ChallengeEvidence.objects.values("assignment_id")
    ).values_list("ref", flat=True)
    return [
        *(f"assignment {ref} records evidence that has no file" for ref in without_files),
        *(f"assignment {ref} has evidence files but records no submission" for ref in without_ref),
    ]


def _evidence_file_problems() -> list[str]:
    found: list[str] = []
    rows = ChallengeEvidence.objects.select_related("stored_file", "assignment").iterator(chunk_size=200)
    for row in rows:
        stored = row.stored_file
        if stored.deleted_at is not None:
            continue  # a purge removed the bytes on purpose (4.15b)
        try:
            matches = files.hash_stored(stored) == (stored.size_bytes, stored.sha256)
        except OSError:
            matches = False
        if not matches:
            found.append(f"evidence {stored.ref} of {row.assignment.ref} is missing or changed")
    return found
