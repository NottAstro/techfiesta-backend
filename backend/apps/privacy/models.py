"""`PurgeRun` (PG-6: one row per run, mutable progress) and `Attestation` (PG-27, append-only).

The table name `privacy_purgerun` and its `state` literals are read by the database function
`reconciliation_purge_begun()`; `tests/privacy/test_foundations.py` pins the contract.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q, Value
from django.db.models.functions import Now

from .types import RUN_REF_PATTERN, STATEMENT_KINDS, AttestationKind, HaltCause, Phase, RunState

ACCOUNT = settings.AUTH_USER_MODEL


def _actor(**kwargs):
    return models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False, **kwargs)


class PurgeRun(models.Model):
    ref = models.CharField(max_length=11)
    state = models.CharField(max_length=17, choices=RunState.choices)
    phase = models.CharField(max_length=8, choices=Phase.choices, default=Phase.ACCOUNTS)
    cursor = models.BigIntegerField(default=0)
    pass_no = models.IntegerField(default=1)
    pass_purged = models.IntegerField(default=0)
    batch_no = models.IntegerField(default=0)
    purged_count = models.IntegerField(default=0)
    skipped = models.JSONField(default=dict)
    snapshot_max_account_id = models.BigIntegerField()
    reason = models.TextField()
    created_by = _actor()
    created_at = models.DateTimeField(db_default=Now())
    correlation_id = models.UUIDField()
    export_name = models.CharField(max_length=80)
    export_sha256 = models.CharField(max_length=64)
    export_bytes = models.BigIntegerField()
    export_rows = models.IntegerField()
    export_snapshot_at = models.DateTimeField()
    export_expires_at = models.DateTimeField()
    export_deleted_at = models.DateTimeField(null=True, blank=True)
    retention_days_at_start = models.IntegerField(null=True, blank=True)
    reconciliation_closed_at = models.DateTimeField(null=True, blank=True)
    started_by = _actor(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    purge_not_before = models.DateTimeField(null=True, blank=True)
    purge_begun_at = models.DateTimeField(null=True, blank=True)
    halted_by = _actor(null=True, blank=True)
    halted_at = models.DateTimeField(null=True, blank=True)
    halt_cause = models.CharField(max_length=20, choices=HaltCause.choices, blank=True, default="")
    halt_code = models.CharField(max_length=40, blank=True, default="")  # the failed gate
    resumed_by = _actor(null=True, blank=True)
    resumed_at = models.DateTimeField(null=True, blank=True)
    ended_by = _actor(null=True, blank=True)  # cancel or close
    ended_at = models.DateTimeField(null=True, blank=True)  # cancelled, closed or completed
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    error_count = models.IntegerField(default=0, db_default=0)  # consecutive failed batches

    class Meta:
        db_table = "privacy_purgerun"
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="privacy_run_ref_key"),
            # At most one run is active (R-5).
            models.UniqueConstraint(
                Value(1),
                condition=Q(state__in=["EXPORTED", "COOLING_OFF", "PURGING", "HALTED"]),
                name="privacy_run_one_active",
            ),
            models.CheckConstraint(condition=Q(state__in=RunState.values), name="privacy_run_state"),
            models.CheckConstraint(condition=Q(phase__in=Phase.values), name="privacy_run_phase"),
            models.CheckConstraint(condition=Q(ref__regex=RUN_REF_PATTERN), name="privacy_run_ref_format"),
            models.CheckConstraint(
                condition=Q(cursor__gte=0)
                & Q(pass_no__gte=1)
                & Q(pass_purged__gte=0)
                & Q(batch_no__gte=0)
                & Q(purged_count__gte=0),
                name="privacy_run_counters",
            ),
            models.CheckConstraint(
                condition=(
                    Q(state="EXPORTED", started_at__isnull=True)
                    | Q(
                        state="COOLING_OFF",
                        started_by__isnull=False,
                        started_at__isnull=False,
                        purge_not_before__isnull=False,
                        purge_begun_at__isnull=True,
                    )
                    | Q(state="PURGING", started_by__isnull=False, purge_begun_at__isnull=False)
                    | (
                        Q(state="HALTED", started_by__isnull=False, halted_at__isnull=False)
                        & ~Q(halt_cause="")
                    )
                    | Q(state="COMPLETED", purge_begun_at__isnull=False, ended_at__isnull=False)
                    | Q(
                        state__in=["CANCELLED", "CLOSED_INCOMPLETE"],
                        ended_by__isnull=False,
                        ended_at__isnull=False,
                    )
                ),
                name="privacy_run_state_shape",
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class Attestation(models.Model):
    """A recorded statement by a named Admin. The team records neither kind; only the institution's own
    confirmation and reference justify one. Append-only for every role: a statement is withdrawn by a later
    `REVOCATION` row, and the latest row of a kind wins. `run_ref` names the run it was given for."""

    kind = models.CharField(max_length=40, choices=AttestationKind.choices)
    actor = _actor()
    reason = models.TextField()
    approval_reference = models.CharField(max_length=200, blank=True, default="")
    run_ref = models.CharField(max_length=11, blank=True, default="", db_default="")
    revokes = models.CharField(max_length=40, blank=True, default="", db_default="")
    created_at = models.DateTimeField(db_default=Now())
    correlation_id = models.UUIDField()

    class Meta:
        db_table = "privacy_attestation"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=AttestationKind.values), name="privacy_attestation_kind"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="privacy_attestation_reason"),
            models.CheckConstraint(
                condition=~Q(kind="INSTITUTIONAL_PURGE_APPROVAL") | ~Q(approval_reference=""),
                name="privacy_attestation_reference",
            ),
            models.CheckConstraint(
                condition=(Q(kind=AttestationKind.REVOCATION) & Q(revokes__in=list(STATEMENT_KINDS)))
                | (~Q(kind=AttestationKind.REVOCATION) & Q(revokes="")),
                name="privacy_attestation_revokes",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.pk}"
