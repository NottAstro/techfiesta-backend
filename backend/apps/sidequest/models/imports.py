"""Result import tables (slice 4.8b; plan B.2): `ResultFile` (the raw upload, linked to every attempt it
produced: FR-SQ-30c, 33) and `ResultRow` (one outcome per row of the file).

`ResultFile` is append-only (privilege and trigger). `ResultRow` is append-only except the one-time bind
columns and the outcome edge `UNMATCHED -> REVIEW_REQUIRED` a bind makes (trigger). Every trigger, the
composite foreign keys and the privilege change are SQL in `migrations/0002_import.py`; schema tests prove
each. The participant name in a file is NOT stored (SB-3): it is for human confirmation only (FR-SQ-30).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from .config import LabSession

ACCOUNT = settings.AUTH_USER_MODEL


class SourceKind(models.TextChoices):
    EXCEL = "EXCEL", "Excel file"
    API_STUB = "API_STUB", "Stub API (tests)"


class RowOutcome(models.TextChoices):
    APPLIED = "APPLIED", "Applied"
    REVIEW_REQUIRED = "REVIEW_REQUIRED", "Review required"
    REJECTED_ROW = "REJECTED_ROW", "Row rejected"
    UNMATCHED = "UNMATCHED", "Unmatched"
    DUPLICATE = "DUPLICATE", "Duplicate"


class ResultFile(models.Model):
    ref = models.CharField(max_length=11)  # RF-XXXXXXXX
    stored_file = models.ForeignKey(
        "files.StoredFile", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    sha256 = models.CharField(max_length=64)  # copied from the StoredFile; a composite key proves the copy
    session = models.ForeignKey(LabSession, on_delete=models.PROTECT, related_name="+", db_index=False)
    source_kind = models.CharField(max_length=12, choices=SourceKind.choices)
    uploaded_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    uploaded_at = models.DateTimeField(db_default=Now())
    original_filename_display = models.CharField(max_length=120, blank=True, default="")  # display only
    row_count = models.IntegerField()
    raw_retained = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_resultfile_ref_key"),
            models.UniqueConstraint(fields=["stored_file"], name="sidequest_resultfile_stored_key"),
            models.UniqueConstraint(
                fields=["session", "sha256"], name="sidequest_resultfile_session_sha_key"
            ),
            models.CheckConstraint(condition=Q(row_count__gte=0), name="sidequest_resultfile_rows"),
            models.CheckConstraint(
                condition=Q(source_kind__in=SourceKind.values), name="sidequest_resultfile_source"
            ),
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="sidequest_resultfile_sha"
            ),
        ]
        indexes = [models.Index(fields=["session", "uploaded_at"], name="sidequest_rf_session_idx")]

    def __str__(self) -> str:
        return self.ref


class ResultRow(models.Model):  # noqa: DJ008  (an internal row: no display name)
    result_file = models.ForeignKey(ResultFile, on_delete=models.PROTECT, related_name="+", db_index=False)
    row_number = models.IntegerField()
    outcome = models.CharField(max_length=16, choices=RowOutcome.choices)
    check_failed = models.CharField(max_length=64, blank=True, default="")
    message = models.CharField(max_length=200, blank=True, default="")
    attempt = models.ForeignKey(
        "sidequest.Attempt", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    # The normalised fields of the row (the participant's name is not stored).
    unique_user_id = models.CharField(max_length=24, blank=True, default="")
    sap_id = models.CharField(max_length=12, blank=True, default="")
    handle = models.CharField(max_length=64, blank=True, default="")
    event_ref = models.CharField(max_length=64, blank=True, default="")
    festival_day = models.IntegerField(null=True, blank=True)
    attempt_number = models.IntegerField(null=True, blank=True)
    tier_code = models.CharField(max_length=24, blank=True, default="")
    accuracy = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    time_taken_ms = models.IntegerField(null=True, blank=True)
    score = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    speed = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    error_count = models.IntegerField(null=True, blank=True)
    external_result_id = models.CharField(max_length=64, blank=True, default="")
    terminal_code = models.CharField(max_length=24, blank=True, default="")
    # The one-time bind (FR-SQ-35d).
    bound_by = models.ForeignKey(
        ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    bound_at = models.DateTimeField(null=True, blank=True)
    bind_reason = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["result_file", "row_number"], name="sidequest_resultrow_file_row_key"
            ),
            models.UniqueConstraint(fields=["id", "result_file"], name="sidequest_resultrow_id_file_key"),
            models.CheckConstraint(condition=Q(row_number__gte=1), name="sidequest_resultrow_number"),
            models.CheckConstraint(
                condition=Q(outcome__in=RowOutcome.values), name="sidequest_resultrow_outcome"
            ),
            # The attempt a row applied to, or duplicated, is always named; a rejected row names none.
            models.CheckConstraint(
                condition=(
                    Q(outcome__in=["APPLIED", "DUPLICATE", "REVIEW_REQUIRED"]) & Q(attempt__isnull=False)
                )
                | Q(outcome="UNMATCHED")
                | (Q(outcome="REJECTED_ROW") & Q(attempt__isnull=True)),
                name="sidequest_resultrow_attempt_shape",
            ),
            models.CheckConstraint(
                condition=(
                    Q(bound_by__isnull=True, bound_at__isnull=True, bind_reason="")
                    | (
                        Q(bound_by__isnull=False, bound_at__isnull=False, attempt__isnull=False)
                        & ~Q(bind_reason="")
                    )
                ),
                name="sidequest_resultrow_bind_shape",
            ),
            models.CheckConstraint(
                condition=Q(accuracy__isnull=True) | (Q(accuracy__gte=0) & Q(accuracy__lte=100)),
                name="sidequest_resultrow_accuracy",
            ),
            models.CheckConstraint(
                condition=Q(time_taken_ms__isnull=True) | Q(time_taken_ms__gt=0),
                name="sidequest_resultrow_time",
            ),
        ]
        indexes = [
            models.Index(fields=["result_file", "row_number"], name="sidequest_rr_file_idx"),
            models.Index(fields=["attempt"], name="sidequest_rr_attempt_idx"),
            models.Index(fields=["outcome"], condition=Q(outcome="UNMATCHED"), name="sidequest_rr_open_idx"),
        ]
