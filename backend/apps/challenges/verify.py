"""Read-only consistency checks (slice 4.9c, plan section 7): every challenge reward belongs to exactly one
rewarded assignment and back, and every evidence file is the one that was submitted."""

from __future__ import annotations

from apps.files import service as files
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType

from . import lifecycle
from .models import AssignmentState as S
from .models import ChallengeAssignment, ChallengeEvidence


def problems() -> list[str]:
    """One line per fault, references only."""
    found: list[str] = []
    rewarded = dict(
        ChallengeAssignment.objects.filter(state=S.REWARDED).values_list("reward_entry_id", "ref")
    )
    ids = dict(ChallengeAssignment.objects.filter(state=S.REWARDED).values_list("reward_entry_id", "pk"))
    entries = LedgerEntry.objects.filter(type=EntryType.CHALLENGE_REWARD, source_type=lifecycle.SOURCE_TYPE)
    seen = set()
    for pk, ref, source_id in entries.values_list("pk", "ref", "source_id").iterator():
        seen.add(pk)
        if str(ids.get(pk)) != source_id:
            found.append(f"reward entry {ref} has no rewarded assignment of its own")
    found.extend(
        f"assignment {ref} records a reward entry that does not exist"
        for pk, ref in rewarded.items()
        if pk not in seen
    )
    rows = ChallengeEvidence.objects.select_related("stored_file", "assignment").iterator(chunk_size=200)
    for row in rows:
        stored = row.stored_file
        if stored.deleted_at is not None:
            continue
        try:
            matches = files.hash_stored(stored) == (stored.size_bytes, stored.sha256)
        except OSError:
            matches = False
        if not matches:
            found.append(f"evidence {stored.ref} of {row.assignment.ref} is missing or changed")
    return found
