"""`IdempotencyRecord` (TB-17, FR-API-6): one row per (account, scope, key).

A client-supplied `Idempotency-Key` makes a retryable mutating request return its original result instead of
acting twice. The row is created `IN_PROGRESS` in the business transaction that creates the resource (the
payment, for payment initiation) and completed once the response is known, so a request that stopped half way
(a gateway outage) is resumed by the same key. The shape CHECKs, the unique key and the guard trigger are in
`0001_initial` (SQL). Only `records.py` writes it.
"""

from __future__ import annotations

from django.db import models
from django.db.models.functions import Now

from apps.accounts.models import Account


class IdempotencyRecord(models.Model):
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    scope = models.CharField(max_length=48)  # the route's name, e.g. "payments-initiate"
    key = models.CharField(max_length=64)  # the client's Idempotency-Key
    request_hash = models.CharField(max_length=64)  # SHA-256 of the canonical request body
    state = models.CharField(max_length=11)  # IN_PROGRESS | COMPLETED
    resource_ref = models.CharField(max_length=32)  # the public ref of what the request created
    status_code = models.SmallIntegerField(null=True)
    response = models.JSONField(null=True)  # our own validated body, stored once
    created_at = models.DateTimeField(db_default=Now())
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "scope", "key"], name="idem_account_scope_key"),
        ]

    def __str__(self) -> str:
        return f"{self.scope}:{self.key}"
