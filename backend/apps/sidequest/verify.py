"""`sidequest_verify`: recompute what the database cannot prove alone (plan A.2, SQ-6). Reports references and
counts only, never a personal value.

1. every attempt's `attempt_number_for_day` is 1..n without a gap per (participant, activity, day);
2. the `ConfigCounter` equals the highest `ConfigVersion`, and the versions run 1..n;
3. an attempt's `config_version` exists and is not newer than the counter;
4. no terminal or participant has two `STARTED` attempts (the partial indexes prove it; reported if bypassed);
5. a `STARTED` attempt belongs to a session that is not closed;
6. (4.8b) every stored result file still has the size and SHA-256 its record states, and a
   `ResultFile` carries the hash of its `StoredFile`;
7. (4.8b) an attempt's result row names that attempt, and the row belongs to the attempt's result file; a
   `SUBMITTED` attempt has a result; no attempt has two result rows.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Count, Max, Q

from apps.files import service as files
from apps.files.models import FilePurpose, StoredFile
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType

from . import clock
from .models import (
    Attempt,
    AttemptNote,
    AttemptState,
    BoardStanding,
    ConfigCounter,
    ConfigVersion,
    DaySettlement,
    FirstCompletion,
    ResultFile,
    ReversalDue,
    ReversalRejectionWaiver,
)


def problems(*, hash_files: bool = True) -> list[str]:
    """`hash_files=False` skips rules 6 and the evidence and photograph bytes: database checks only."""
    found: list[str] = []
    groups: dict[tuple[int, int, int], list[tuple[int, str]]] = {}
    for a in Attempt.objects.order_by("id").values(
        "ref", "participant_id", "activity_id", "festival_day", "attempt_number_for_day"
    ):
        groups.setdefault((a["participant_id"], a["activity_id"], a["festival_day"]), []).append(
            (a["attempt_number_for_day"], a["ref"])
        )
    for numbers in groups.values():
        got = sorted(n for n, _ in numbers)
        if got != list(range(1, len(got) + 1)):
            found.append(f"{numbers[0][1]}: attempt numbers {got} are not 1..{len(got)}")
    counter = ConfigCounter.objects.get(pk=1).version
    agg = ConfigVersion.objects.aggregate(top=Max("version"), n=Count("version"))
    if agg["top"] != counter or agg["n"] != counter:
        found.append(f"configuration counter {counter} against {agg['n']} snapshots (highest {agg['top']})")
    for ref in Attempt.objects.filter(config_version_id__gt=counter).values_list("ref", flat=True):
        found.append(f"{ref}: config_version newer than the counter")
    for field in ("terminal_assigned_id", "participant_id"):
        qs = Attempt.objects.filter(state=AttemptState.STARTED)
        if field == "terminal_assigned_id":
            qs = qs.filter(terminal_assigned__isnull=False)
        for row in qs.values(field).annotate(n=Count("id")).filter(n__gt=1):
            found.append(f"{field} {row[field]} has {row['n']} STARTED attempts")
    for ref in Attempt.objects.filter(
        state=AttemptState.STARTED, session__closed_at__isnull=False
    ).values_list("ref", flat=True):
        found.append(f"{ref}: STARTED in a closed session")
    found.extend(_result_problems(hash_files))
    found.extend(_review_problems(hash_files))
    found.extend(_leaderboard_problems())
    return found


def _result_problems(hash_files: bool) -> list[str]:
    found: list[str] = []
    for rf in ResultFile.objects.select_related("stored_file").order_by("id"):
        stored = rf.stored_file
        if stored.sha256 != rf.sha256:
            found.append(f"{rf.ref}: the recorded hash differs from its stored file's")
        if stored.deleted_at is not None or not hash_files:
            continue  # a purge removed the bytes on purpose (4.15b), or database checks only
        try:
            size, digest = files.hash_stored(stored)
        except OSError:
            found.append(f"{rf.ref}: the stored file {stored.ref} cannot be read")
            continue
        if size != stored.size_bytes or digest != stored.sha256:
            found.append(f"{rf.ref}: the stored file {stored.ref} does not match its size and hash")
    for ref, row_file, attempt_file in Attempt.objects.filter(result_row__isnull=False).values_list(
        "ref", "result_row__result_file_id", "result_file_id"
    ):
        if row_file != attempt_file:
            found.append(f"{ref}: its result row belongs to another result file")
    for ref in (
        Attempt.objects.filter(result_row__isnull=False)
        .exclude(result_row__attempt_id=models.F("pk"))
        .values_list("ref", flat=True)
    ):
        found.append(f"{ref}: its result row names another attempt")
    for ref in Attempt.objects.filter(
        Q(mystery_config__isnull=True) | Q(verification_method="FILE_IMPORT"),
        state=AttemptState.SUBMITTED,
        result_row__isnull=True,
    ).values_list("ref", flat=True):
        found.append(f"{ref}: SUBMITTED with no result")
    return found


def _review_problems(hash_files: bool) -> list[str]:
    """4.8c integrity checks: DISQUALIFIED attempts without reversal/waiver, reward entries <-> attempts,
    and orphan SQ_EVIDENCE stored files."""
    found: list[str] = []
    now = clock.instant()
    reversed_ids = set(
        LedgerEntry.objects.filter(
            type__in=(EntryType.REVERSAL.value,), reverses_id__isnull=False
        ).values_list("reverses_id", flat=True)
    )
    due_by_entry = {due.entry_id: due for due in ReversalDue.objects.all()}
    # 4.14c: an Admin's waiver of a filed and rejected reversal (the database ties it to a rejected one)
    waived_due_ids = set(ReversalRejectionWaiver.objects.values_list("due_id", flat=True))
    disqualified = list(
        Attempt.objects.filter(state=AttemptState.DISQUALIFIED).only(
            "id", "ref", "reward_entry_id", "first_completion_entry_id", "reviewed_at"
        )
    )
    disq_ids = [a.pk for a in disqualified]
    standing_entries_by_attempt: dict[int, list[int]] = {}
    if disq_ids:
        for att_id, eid in (
            BoardStanding.objects.filter(attempt_id__in=disq_ids, reward_entry_id__isnull=False)
            .order_by("id")
            .values_list("attempt_id", "reward_entry_id")
        ):
            standing_entries_by_attempt.setdefault(att_id, []).append(eid)

    for attempt in disqualified:
        seen_eids: set[int] = set()
        for entry_id in (
            attempt.reward_entry_id,
            attempt.first_completion_entry_id,
            *standing_entries_by_attempt.get(attempt.pk, ()),
        ):
            if entry_id is None or entry_id in seen_eids or entry_id in reversed_ids:
                continue
            seen_eids.add(entry_id)
            due = due_by_entry.get(entry_id)
            if due is not None and (due.waived_at is not None or due.pk in waived_due_ids):
                continue
            since = (due.raised_at if due is not None else attempt.reviewed_at) or now
            age_s = max(0, int((now - since).total_seconds()))
            if due is None:
                detail = "no ReversalDue row"
            elif due.reversal_request_ref:
                detail = f"ReversalDue {due.ref} filed ({due.reversal_request_ref})"
            else:
                detail = f"open ReversalDue {due.ref}"
            found.append(f"{attempt.ref}: DISQUALIFIED_UNREVERSED entry {entry_id} (age {age_s}s; {detail})")

    # Ledger <-> SideQuest agreement (plan C.6)
    for attempt in Attempt.objects.filter(state=AttemptState.REWARDED).select_related(
        "reward_entry", "first_completion_entry"
    ):
        if attempt.reward_entry_id is None and attempt.first_completion_entry_id is None:
            found.append(f"{attempt.ref}: REWARDED with no ledger entry")
        for entry in (attempt.reward_entry, attempt.first_completion_entry):
            if entry is not None and (
                entry.participant_id != attempt.participant_id or entry.type != EntryType.QUEST_REWARD.value
            ):
                found.append(f"{attempt.ref}: reward entry {entry.ref} participant or type mismatch")

    attempts_by_ref = {
        row["ref"]: row
        for row in Attempt.objects.values(
            "id", "ref", "participant_id", "state", "reward_entry_id", "first_completion_entry_id"
        )
    }
    attempts_by_id = {row["id"]: row for row in attempts_by_ref.values()}
    first_by_participant = {
        row["participant_id"]: row
        for row in FirstCompletion.objects.values("participant_id", "attempt_id", "reward_posted")
    }
    for entry in LedgerEntry.objects.filter(source_type="quest_attempt"):
        a = attempts_by_ref.get(entry.source_id)
        if (
            a is None
            or a["reward_entry_id"] != entry.pk
            or a["participant_id"] != entry.participant_id
            or a["state"] not in (AttemptState.REWARDED, AttemptState.DISQUALIFIED)
        ):
            found.append(f"{entry.ref}: quest_attempt entry lacks a REWARDED/DISQUALIFIED attempt")
    for entry in LedgerEntry.objects.filter(source_type="quest_first"):
        fc = first_by_participant.get(entry.participant_id)
        a = attempts_by_id.get(fc["attempt_id"]) if fc else None
        if (
            fc is None
            or not fc["reward_posted"]
            or a is None
            or a["first_completion_entry_id"] != entry.pk
            or a["state"] not in (AttemptState.REWARDED, AttemptState.DISQUALIFIED)
        ):
            found.append(f"{entry.ref}: quest_first entry lacks a REWARDED/DISQUALIFIED FirstCompletion")

    referenced_evidence = set(
        AttemptNote.objects.filter(stored_file__isnull=False).values_list("stored_file_id", flat=True)
    )
    for sf in StoredFile.objects.filter(purpose=FilePurpose.SQ_EVIDENCE, deleted_at__isnull=True).order_by(
        "id"
    ):
        if sf.pk not in referenced_evidence:
            found.append(f"{sf.ref}: orphan SQ_EVIDENCE stored file")
        elif hash_files:
            try:
                size, digest = files.hash_stored(sf)
            except OSError:
                found.append(f"{sf.ref}: the evidence file cannot be read")
            else:
                if size != sf.size_bytes or digest != sf.sha256:
                    found.append(f"{sf.ref}: the evidence file does not match its size and hash")

    referenced_photos = set(
        Attempt.objects.filter(mystery_photo__isnull=False).values_list("mystery_photo_id", flat=True)
    )
    for sf in StoredFile.objects.filter(purpose=FilePurpose.MYSTERY_PHOTO, deleted_at__isnull=True).order_by(
        "id"
    ):
        if sf.pk not in referenced_photos:
            found.append(f"{sf.ref}: orphan MYSTERY_PHOTO stored file")
        elif hash_files:
            try:
                size, digest = files.hash_stored(sf)
            except OSError:
                found.append(f"{sf.ref}: the mystery photo cannot be read")
            else:
                if size != sf.size_bytes or digest != sf.sha256:
                    found.append(f"{sf.ref}: the mystery photo does not match its size and hash")
    return found


def _leaderboard_problems() -> list[str]:
    """4.8d integrity checks: DaySettlement counts, BoardStanding <-> LEADERBOARD_REWARD ledger entries."""
    found: list[str] = []
    standing_counts = {
        row["settlement_id"]: row["n"]
        for row in BoardStanding.objects.values("settlement_id").annotate(n=Count("id"))
    }
    payout_stats = {
        row["settlement_id"]: row
        for row in BoardStanding.objects.filter(reward_coins__gt=0)
        .values("settlement_id")
        .annotate(n=Count("id"), total=models.Sum("reward_coins"))
    }
    for ds in DaySettlement.objects.order_by("id"):
        actual_count = standing_counts.get(ds.pk, 0)
        if actual_count != ds.standing_count:
            found.append(f"{ds.ref}: standing_count {ds.standing_count} != {actual_count}")
        stats = payout_stats.get(ds.pk) or {"n": 0, "total": 0}
        if stats["n"] != ds.payout_count or (stats["total"] or 0) != ds.payout_coins:
            found.append(f"{ds.ref}: payout summary mismatches its BoardStanding rows")
    standing_by_entry: dict[int, tuple[int, int]] = {}
    for st in BoardStanding.objects.select_related("reward_entry").filter(reward_entry_id__isnull=False):
        entry = st.reward_entry
        standing_by_entry[st.reward_entry_id] = (st.participant_id, st.reward_coins)
        if (
            entry is None
            or entry.type != EntryType.LEADERBOARD_REWARD.value
            or entry.participant_id != st.participant_id
            or entry.amount != st.reward_coins
        ):
            found.append(f"BoardStanding#{st.pk}: LEADERBOARD_REWARD entry mismatch")
    for entry in LedgerEntry.objects.filter(source_type="leaderboard_rank"):
        pair = standing_by_entry.get(entry.pk)
        if pair is None or pair != (entry.participant_id, entry.amount):
            found.append(f"{entry.ref}: leaderboard_rank entry lacks matching BoardStanding")
    return found


def counts() -> dict[str, int]:
    return {row["state"]: row["n"] for row in Attempt.objects.values("state").annotate(n=Count("id"))}
