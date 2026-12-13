# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The reconciliation records (plan 4.14b, section B.2; RC-1 to RC-12).

* `Run` (RC-2): one gateway reconciliation of one flow, started by an Admin and executed by a background
  task. Mutable only along QUEUED -> RUNNING -> DONE or FAILED (a trigger refuses every other change).
* `Item` and `Acknowledgement` and `CloseoutEvent`: append-only for every role (REVOKE plus triggers).
* `CloseoutState`: the singleton that says whether reconciliation is closed. A guard trigger ties `CLOSED` to
  a `CLOSED` event written in the same transaction and refuses a reopening once any personal data has been
  purged (RC-11); the database proves both, not this module.

Only the unique constraints and indexes are declared here. The CHECKs and the triggers are SQL in `0001`."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

_ACCOUNT = settings.AUTH_USER_MODEL


class Run(models.Model):
    ref = models.CharField(max_length=11)  # RR-XXXXXXXX
    flow = models.CharField(max_length=13)
    scope = models.CharField(max_length=6)  # FULL or WINDOW
    state = models.CharField(max_length=7)
    since = models.DateTimeField(null=True)  # set when the run starts (FULL: the flow's earliest payment)
    until = models.DateTimeField(null=True)
    counts = models.JSONField(default=dict)
    error_code = models.CharField(max_length=16, null=True)  # noqa: DJ001
    requested_by = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(db_default=Now())
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    flow_watermark = models.DateTimeField(null=True)  # RC-4: NULL = the flow had no payment or receipt
    correlation_id = models.UUIDField()

    class Meta:
        db_table = "reconciliation_run"
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="recon_run_ref_key"),
            # RC-2: one non-terminal run per flow.
            models.UniqueConstraint(
                fields=["flow"],
                condition=Q(state__in=["QUEUED", "RUNNING"]),
                name="recon_run_one_active",
            ),
        ]
        indexes = [models.Index(fields=["flow", "-id"], name="recon_run_flow_idx")]

    def __str__(self) -> str:
        return self.ref


class Item(models.Model):
    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name="items", db_index=False)
    klass = models.CharField(max_length=20)
    payment_ref = models.CharField(max_length=11, null=True)  # noqa: DJ001
    gateway_order_id = models.CharField(max_length=64, null=True)  # noqa: DJ001
    gateway_payment_id = models.CharField(max_length=64, null=True)  # noqa: DJ001
    system_amount_paise = models.BigIntegerField(null=True)
    gateway_amount_paise = models.BigIntegerField(null=True)
    subject_key = models.CharField(max_length=160)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "reconciliation_item"
        indexes = [
            models.Index(fields=["run", "klass", "id"], name="recon_item_run_idx"),
            models.Index(fields=["subject_key"], name="recon_item_subject_idx"),
        ]

    def __str__(self) -> str:
        return self.subject_key


class Acknowledgement(models.Model):
    subject_key = models.CharField(max_length=160)
    kind = models.CharField(max_length=9)
    disposition = models.CharField(max_length=21)
    reason = models.TextField()
    actor = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    correlation_id = models.UUIDField()

    class Meta:
        db_table = "reconciliation_acknowledgement"
        constraints = [models.UniqueConstraint(fields=["subject_key"], name="recon_ack_key")]

    def __str__(self) -> str:
        return self.subject_key


class CloseoutEvent(models.Model):
    seq = models.IntegerField()
    kind = models.CharField(max_length=8)  # CLOSED or REOPENED
    actor = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
    report = models.JSONField(null=True)  # CLOSED only: refs, codes and counts (B.5.4)
    report_sha256 = models.CharField(max_length=64, null=True)  # noqa: DJ001
    # The transaction that wrote the row, set by a trigger (never by the caller): the guard on the state row
    # compares it with the current transaction (RC-11). Not `xmin`, which is the sub-transaction's id inside
    # a savepoint.
    txid = models.BigIntegerField(db_default=0)
    created_at = models.DateTimeField(db_default=Now())
    correlation_id = models.UUIDField()

    class Meta:
        db_table = "reconciliation_closeoutevent"
        constraints = [models.UniqueConstraint(fields=["seq"], name="recon_event_seq_key")]

    def __str__(self) -> str:
        return f"{self.seq}:{self.kind}"


class CloseoutState(models.Model):
    id = models.SmallIntegerField(primary_key=True)  # always 1 (a CHECK)
    state = models.CharField(max_length=6)
    current_event = models.ForeignKey(
        CloseoutEvent, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    version = models.IntegerField()

    class Meta:
        db_table = "reconciliation_closeoutstate"

    def __str__(self) -> str:
        return self.state
