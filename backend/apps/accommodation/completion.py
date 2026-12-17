"""Post-festival accommodation completion (slice 4.13b WX-18; SRS §12.5).

Moves every CONFIRMED application to COMPLETED (`completed_at = statement_timestamp()`) in batches of 200,
ascending id order, `FOR NO KEY UPDATE`, one transaction per batch, leaving applications awaiting review
untouched and counting them in the response (`left_paid`, a name kept from 4.13b). Refused 409
`errors.festival` if `festival_end_date` is unset
or the current IST date is not after it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import OperationalError, connection, transaction
from django.db.models import Q
from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.db.timeouts import local_timeouts
from apps.core.errors import ApiError, ErrorCode
from apps.festival.models import PlatformSettings

from . import locks
from .errors import conflict
from .models import Application
from .types import ApplicationState

BATCH_SIZE = 200
LOCK_TIMEOUT_SECONDS = 5


@dataclass(frozen=True)
class CompletionOutcome:
    completed: int
    left_paid: int


def _festival_today_ist():
    with connection.cursor() as cursor:
        cursor.execute("SELECT (statement_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")
        return cursor.fetchone()[0]


def _ensure_festival_ended() -> None:
    settings_row = PlatformSettings.objects.only("festival_end_date").get(pk=1)
    end_date = settings_row.festival_end_date
    if end_date is None:
        raise conflict("festival", "Set the festival dates before completing accommodation bookings.")
    today = _festival_today_ist()
    if today <= end_date:
        raise conflict("festival", "Accommodation bookings can be completed only after the festival ends.")


def complete_after_festival(
    *,
    actor: Account,
    reason: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> CompletionOutcome:
    """Move all CONFIRMED applications to COMPLETED in deterministic ascending-id batches."""
    _ensure_festival_ended()

    completed_total = 0
    batch_number = 0
    last_id = 0

    while True:
        batch_number += 1

        def run_batch(after_id: int = last_id, batch_idx: int = batch_number) -> tuple[int, int | None]:
            with transaction.atomic():
                with local_timeouts(lock=LOCK_TIMEOUT_SECONDS):
                    pairs = list(
                        Application.objects.filter(
                            state=ApplicationState.CONFIRMED.value,
                            pk__gt=after_id,
                        )
                        .order_by("id")
                        .values_list("id", "applicant_id")[:BATCH_SIZE]
                    )
                    if not pairs:
                        return 0, None
                    candidate_ids = [pk for pk, _ in pairs]
                    applicant_ids = [applicant_id for _, applicant_id in pairs]
                    batch_end = candidate_ids[-1]
                    locks.lock_accounts(
                        applicant_ids, actor_id=actor.pk
                    )  # G1 actor FOR SHARE + applicants FOR KEY SHARE
                    for pk in candidate_ids:
                        locks.lock_row("accommodation_application", "id", pk, locks.NO_KEY_UPDATE)
                    locked_rows = list(
                        Application.objects.select_related("applicant")
                        .filter(pk__in=candidate_ids, state=ApplicationState.CONFIRMED.value)
                        .order_by("id")
                    )
                    if locked_rows:
                        moved_pks = [row.pk for row in locked_rows]
                        Application.objects.filter(
                            pk__in=moved_pks, state=ApplicationState.CONFIRMED.value
                        ).update(state=ApplicationState.COMPLETED.value, completed_at=Now())
                        for row in locked_rows:
                            audit.record(
                                AuditAction.ACCOMMODATION_COMPLETED,
                                actor=actor,
                                correlation_id=correlation_id,
                                source_address=source_address,
                                participant=row.applicant,
                                target=("accommodation_application", row.ref),
                                reason=reason,
                                previous_status=ApplicationState.CONFIRMED.value,
                                new_status=ApplicationState.COMPLETED.value,
                                metadata={"batch": batch_idx},
                            )
                    return len(locked_rows), batch_end

        try:
            moved_count, batch_end = retry_on_conflict(run_batch)
        except OperationalError as exc:
            raise ApiError(
                ErrorCode.SERVER_ERROR,
                "Another decision is touching these bookings right now. Please try again shortly.",
                status=503,
            ) from exc

        completed_total += moved_count
        if batch_end is None:
            break
        last_id = batch_end

    awaiting = Q(state__in=[ApplicationState.PAID.value]) | Q(
        state=ApplicationState.SUBMITTED.value, total_paise__isnull=True
    )
    left_paid = Application.objects.filter(awaiting).count()
    return CompletionOutcome(completed=completed_total, left_paid=left_paid)
