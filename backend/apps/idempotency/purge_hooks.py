"""Cached response bodies can echo submitted data (PG-7): the account's rows go with the account, every row at
FINALISE."""

from __future__ import annotations

from .models import IdempotencyRecord


def has_residue(account_id: int) -> bool:
    return IdempotencyRecord.objects.filter(account_id=account_id).exists()


def purge_account(account_id: int) -> dict[str, int]:
    return {"idempotency": IdempotencyRecord.objects.filter(account_id=account_id).delete()[0]}


def purge_all() -> int:
    return IdempotencyRecord.objects.all().delete()[0]


def count() -> int:
    return IdempotencyRecord.objects.count()
