"""Cached response bodies can echo submitted data (PG-7): the account's rows go with the account, every row at
FINALISE."""

from __future__ import annotations

from datetime import datetime

from django.db.models import Q

from .models import IdempotencyRecord
from .records import COMPLETED


def has_residue(account_id: int) -> bool:
    return IdempotencyRecord.objects.filter(account_id=account_id).exists()


def purge_account(account_id: int) -> dict[str, int]:
    return {"idempotency": IdempotencyRecord.objects.filter(account_id=account_id).delete()[0]}


def purge_finished(*, older_than: datetime) -> int:
    """FINALISE: every row of a purged account, and completed rows created before `older_than`. A request
    still in progress keeps its row, and so does a recent replay of someone who was not purged."""
    gone = Q(account__personal_data_purged_at__isnull=False) | (
        Q(created_at__lt=older_than) & Q(state=COMPLETED)
    )
    return IdempotencyRecord.objects.filter(gone).delete()[0]


def count() -> int:
    return IdempotencyRecord.objects.count()
