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
from django.db.models import Count, Max

from apps.files import service as files

from .models import Attempt, AttemptState, ConfigCounter, ConfigVersion, ResultFile


def problems() -> list[str]:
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
        for row in (
            Attempt.objects.filter(state=AttemptState.STARTED)
            .values(field)
            .annotate(n=Count("id"))
            .filter(n__gt=1)
        ):
            found.append(f"{field} {row[field]} has {row['n']} STARTED attempts")
    for ref in Attempt.objects.filter(
        state=AttemptState.STARTED, session__closed_at__isnull=False
    ).values_list("ref", flat=True):
        found.append(f"{ref}: STARTED in a closed session")
    found.extend(_result_problems())
    return found


def _result_problems() -> list[str]:
    found: list[str] = []
    for rf in ResultFile.objects.select_related("stored_file").order_by("id"):
        stored = rf.stored_file
        if stored.sha256 != rf.sha256:
            found.append(f"{rf.ref}: the recorded hash differs from its stored file's")
        if stored.deleted_at is not None:
            continue  # a purge removed the bytes on purpose (4.15b)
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
    for ref in Attempt.objects.filter(state=AttemptState.SUBMITTED, result_row__isnull=True).values_list(
        "ref", flat=True
    ):
        found.append(f"{ref}: SUBMITTED with no result")
    return found


def counts() -> dict[str, int]:
    return {row["state"]: row["n"] for row in Attempt.objects.values("state").annotate(n=Count("id"))}
