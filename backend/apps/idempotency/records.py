"""Claiming, completing and replaying an `Idempotency-Key` (TB-17, FR-API-6; AJ-12 rules).

The key is 8 to 64 characters of `[A-Za-z0-9_-]`. The request hash is the SHA-256 of the canonical JSON of the
request's own fields, so the same key with another body is a conflict, not a replay. `lookup` and `claim` are
for use inside the caller's `transaction.atomic()` block, after the lock that serialises requests on the same
resource; the unique constraint is the second line of defence when a caller skips the lookup.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from django.db import transaction
from django.db.models.functions import Now

from .models import IdempotencyRecord

KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
IN_PROGRESS = "IN_PROGRESS"
COMPLETED = "COMPLETED"


class KeyConflict(Exception):
    """Another request already holds this (account, scope, key): `lookup` it and replay or resume."""


def valid_key(value: object) -> bool:
    return isinstance(value, str) and KEY_PATTERN.fullmatch(value) is not None


def request_hash(fields: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON (sorted keys, no spaces) of the request's own fields."""
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def lookup(*, account_id: int, scope: str, key: str) -> IdempotencyRecord | None:
    return IdempotencyRecord.objects.filter(account_id=account_id, scope=scope, key=key).first()


def by_resource(*, account_id: int, scope: str, resource_ref: str) -> IdempotencyRecord | None:
    return IdempotencyRecord.objects.filter(
        account_id=account_id, scope=scope, resource_ref=resource_ref
    ).first()


def claim(
    *, account_id: int, scope: str, key: str, request_hash: str, resource_ref: str
) -> IdempotencyRecord:
    """Insert the `IN_PROGRESS` record. A second claim on one (account, scope, key) raises `KeyConflict`
    (`idem_account_scope_key`); the savepoint keeps the caller's transaction usable."""
    from django.db import IntegrityError

    try:
        with transaction.atomic():
            return IdempotencyRecord.objects.create(
                account_id=account_id,
                scope=scope,
                key=key,
                request_hash=request_hash,
                state=IN_PROGRESS,
                resource_ref=resource_ref,
            )
    except IntegrityError as exc:
        if "idem_account_scope_key" in str(exc):
            raise KeyConflict from exc
        raise


def complete(record: IdempotencyRecord, *, status_code: int, response: dict[str, Any]) -> None:
    """`IN_PROGRESS` to `COMPLETED`, once. A record that is already complete is left as it is."""
    IdempotencyRecord.objects.filter(pk=record.pk, state=IN_PROGRESS).update(
        state=COMPLETED, status_code=status_code, response=response, completed_at=Now()
    )
