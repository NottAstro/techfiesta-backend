# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""One `Idempotency-Key` discipline for the four mutating routes (apply, acknowledge, close, reopen).

`within` and `claim_first` find the (account, scope, key) record: a completed one with the same request hash
replays its first answer; another hash is a 409 (the key was used for a different request); none claims a
record, runs the operation and completes the record with its answer. The idempotency table keeps only 2xx
answers (a CHECK), so a refusal (an `ApiError`) is never stored: it propagates, and a retry runs again.

Two shapes:
* `claim_first` (the apply route): the record is claimed and committed first, the operation runs outside any
  transaction (it calls the gateway), and the record is completed afterwards. A request that died half way is
  resumed by the same key, and the operation is itself safe to repeat (a payment that is already applied
  answers 409).
* `within(...)` (acknowledge, close, reopen): the whole operation, the claim and the completion are in the
  caller's one transaction, so a rollback leaves no record behind.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.db import connection, transaction

from apps.core.errors import ApiError
from apps.idempotency import records

from .errors import conflict

Answer = tuple[int, dict[str, Any]]


def _mismatch() -> ApiError:
    return conflict(
        "idempotency_key", "This Idempotency-Key was already used for a different request.", "KEY_REUSED"
    )


def _replay(existing, request_hash: str) -> Answer | None:
    if existing.request_hash != request_hash:
        raise _mismatch()
    if existing.state == records.COMPLETED and isinstance(existing.response, dict):
        return existing.status_code, existing.response
    return None


def within(
    *,
    account_id: int,
    scope: str,
    key: str,
    fields: dict[str, Any],
    resource_ref: str,
    operation: Callable[[], Answer],
) -> Answer:
    """The replay check, the operation and the completion, in the caller's open transaction. A concurrent
    request holding the same key makes `claim` raise `KeyConflict` after the first one commits; the caller's
    transaction is rolled back by that error, and the route retries once to replay."""
    request_hash = records.request_hash(fields)
    existing = records.lookup(account_id=account_id, scope=scope, key=key)
    if existing is not None:
        replayed = _replay(existing, request_hash)
        if replayed is not None:
            return replayed
    record = existing or records.claim(
        account_id=account_id, scope=scope, key=key, request_hash=request_hash, resource_ref=resource_ref
    )
    status, body = operation()  # a refusal propagates and rolls the caller's transaction (the claim) back
    records.complete(record, status_code=status, response=body)
    return status, body


def claim_first(
    *,
    account_id: int,
    scope: str,
    key: str,
    fields: dict[str, Any],
    resource_ref: str,
    operation: Callable[[], Answer],
) -> Answer:
    request_hash = records.request_hash(fields)
    with transaction.atomic():
        existing = records.lookup(account_id=account_id, scope=scope, key=key)
        if existing is not None:
            replayed = _replay(existing, request_hash)
            if replayed is not None:
                return replayed
            record = existing  # IN_PROGRESS: a request that stopped half way is resumed
        else:
            try:
                record = records.claim(
                    account_id=account_id,
                    scope=scope,
                    key=key,
                    request_hash=request_hash,
                    resource_ref=resource_ref,
                )
            except records.KeyConflict:
                raise conflict(
                    "idempotency_key", "A request with this key is still running.", "KEY_IN_PROGRESS"
                ) from None
    # review L-3: two requests with one key never run the operation together (a session advisory lock on the
    # record; the second is refused while the first runs, and may retry).
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", [f"recon-idem:{record.pk}"])
        if not cursor.fetchone()[0]:
            raise conflict("idempotency_key", "A request with this key is still running.", "KEY_IN_PROGRESS")
    try:
        # a request that finished while this one waited is replayed, never run twice
        again = records.lookup(account_id=account_id, scope=scope, key=key)
        if again is not None:
            replayed = _replay(again, request_hash)
            if replayed is not None:
                return replayed
        status, body = operation()  # a refusal propagates; the claim stays IN_PROGRESS and the key may retry
        with transaction.atomic():  # completed before the lock is released
            records.complete(record, status_code=status, response=body)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", [f"recon-idem:{record.pk}"])
    return status, body
