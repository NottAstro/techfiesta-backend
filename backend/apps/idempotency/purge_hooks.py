"""Cached response bodies can echo submitted data (PG-7): the account's rows go with the account, every row at
FINALISE."""

from __future__ import annotations

from datetime import datetime

from django.db.models import Q

from apps.accounts.models import Role

from .models import IdempotencyRecord


def has_residue(account_id: int) -> bool:
    return IdempotencyRecord.objects.filter(account_id=account_id).exists()


def purge_account(account_id: int) -> dict[str, int]:
    return {"idempotency": IdempotencyRecord.objects.filter(account_id=account_id).delete()[0]}


def purge_finished(*, older_than: datetime) -> int:
    """FINALISE: every participant row, and any other row created before `older_than`."""
    gone = Q(account__role=Role.PARTICIPANT) | Q(created_at__lt=older_than)
    return IdempotencyRecord.objects.filter(gone).delete()[0]


def count() -> int:
    return IdempotencyRecord.objects.count()
