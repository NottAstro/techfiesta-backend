"""4.8c review, flags, evidence notes, first completion and reversals due (plan C.2).

Every model here is append-only (TB-49 triggers + REVOKE UPDATE, DELETE, TRUNCATE for the runtime role on
append-only tables), except `ReversalDue`, whose one-time outcome columns (filed OR waived) are set once and
frozen by trigger. A filed reversal that was then rejected is waived in its own append-only table
(`ReversalRejectionWaiver`, 4.14c).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from .attempts import Attempt, ReviewDecisionKind
from .config import LabSession

ACCOUNT = settings.AUTH_USER_MODEL


class FlagObservation(models.TextChoices):
    PHONE = "PHONE", "Phone use"
    SECOND_PERSON = "SECOND_PERSON", "Second person"
    CHANGED_TERMINAL = "CHANGED_TERMINAL", "Changed terminal"
    SHARED_TERMINAL = "SHARED_TERMINAL", "Shared terminal"
    SWAPPED_SEATS = "SWAPPED_SEATS", "Swapped seats"
    OUTSIDE_ASSISTANCE = "OUTSIDE_ASSISTANCE", "Outside assistance"
    OTHER = "OTHER", "Other"


class RecommendedOutcome(models.TextChoices):
    DISQUALIFY = "DISQUALIFY", "Disqualify"


class ResolutionKind(models.TextChoices):
    REVIEWED = "REVIEWED", "Reviewed"
    FORCE_SETTLED = "FORCE_SETTLED", "Force-settled"
    DISMISSED = "DISMISSED", "Dismissed"
    DISQUALIFIED = "DISQUALIFIED", "Disqualified"


class NoteKind(models.TextChoices):
    NOTE = "NOTE", "Note"
    EVIDENCE = "EVIDENCE", "Evidence"
    REASON_CODE = "REASON_CODE", "Reason code"
    TERMINAL_INFO = "TERMINAL_INFO", "Terminal info"
    OBSERVED_BEHAVIOUR = "OBSERVED_BEHAVIOUR", "Observed behaviour"


class ProctorFlag(models.Model):
    """Append-only flag raised by a Proctor, Coordinator, Manager or Admin (FR-SQ-39, FR-DATA-10)."""

    ref = models.CharField(max_length=11)  # PF-XXXXXXXX
    attempt = models.ForeignKey(Attempt, on_delete=models.PROTECT, related_name="flags", db_index=False)
    raised_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    observation = models.CharField(max_length=24, choices=FlagObservation.choices)
    reason = models.TextField()
    recommended_outcome = models.CharField(max_length=16, blank=True, default="", db_default="")
    terminal_code = models.CharField(max_length=24, blank=True, default="", db_default="")
    session = models.ForeignKey(
        LabSession, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    is_post_reward = models.BooleanField(default=False, db_default=False)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_proctorflag_ref_key"),
            models.CheckConstraint(
                condition=Q(observation__in=FlagObservation.values), name="sidequest_flag_observation"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="sidequest_flag_reason"),
            models.CheckConstraint(
                condition=Q(recommended_outcome="") | Q(recommended_outcome__in=RecommendedOutcome.values),
                name="sidequest_flag_recommendation",
            ),
        ]
        indexes = [
            models.Index(fields=["attempt", "created_at"], name="sidequest_flag_attempt_idx"),
            models.Index(fields=["session"], name="sidequest_flag_session_idx"),
            models.Index(fields=["raised_by"], name="sidequest_flag_actor_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class FlagResolution(models.Model):
    """SC-1: closes one `ProctorFlag` without mutating `ProctorFlag` itself. Append-only."""

    flag = models.OneToOneField(
        ProctorFlag, on_delete=models.PROTECT, related_name="resolution", db_index=False
    )
    kind = models.CharField(max_length=16, choices=ResolutionKind.choices)
    decision = models.CharField(max_length=24)
    resolved_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    resolved_at = models.DateTimeField()
    reason = models.TextField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=ResolutionKind.values), name="sidequest_flagres_kind"
            ),
            models.CheckConstraint(condition=~Q(decision=""), name="sidequest_flagres_decision"),
            models.CheckConstraint(condition=~Q(reason=""), name="sidequest_flagres_reason"),
        ]
        indexes = [models.Index(fields=["resolved_by"], name="sidequest_flagres_actor_idx")]

    def __str__(self) -> str:
        return f"{self.flag_id}:{self.kind}"


class ReversalDue(models.Model):
    """SC-8: recorded by the system when a `REWARDED` attempt is disqualified. Append-only except one
    one-time outcome (filed via 4.4b `request_reversal` OR waived by Admin)."""

    ref = models.CharField(max_length=11)  # RD-XXXXXXXX
    attempt = models.ForeignKey(
        Attempt, on_delete=models.PROTECT, related_name="reversals_due", db_index=False
    )
    flag = models.ForeignKey(
        ProctorFlag, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    entry = models.ForeignKey(
        "ledger.LedgerEntry", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    raised_at = models.DateTimeField(db_default=Now())
    reason = models.TextField()
    reversal_request_ref = models.CharField(max_length=16, blank=True, default="", db_default="")
    filed_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    filed_at = models.DateTimeField(null=True, blank=True)
    waived_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    waived_at = models.DateTimeField(null=True, blank=True)
    waive_reason = models.TextField(blank=True, default="", db_default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_reversaldue_ref_key"),
            models.UniqueConstraint(fields=["entry"], name="sidequest_reversaldue_entry_key"),
            models.CheckConstraint(condition=~Q(reason=""), name="sidequest_revdue_reason"),
            models.CheckConstraint(
                condition=(
                    Q(
                        reversal_request_ref="",
                        filed_by__isnull=True,
                        filed_at__isnull=True,
                        waived_by__isnull=True,
                        waived_at__isnull=True,
                        waive_reason="",
                    )
                    | (
                        ~Q(reversal_request_ref="")
                        & Q(
                            filed_by__isnull=False,
                            filed_at__isnull=False,
                            waived_by__isnull=True,
                            waived_at__isnull=True,
                            waive_reason="",
                        )
                    )
                    | (
                        Q(reversal_request_ref="", filed_by__isnull=True, filed_at__isnull=True)
                        & Q(waived_by__isnull=False, waived_at__isnull=False)
                        & ~Q(waive_reason="")
                    )
                ),
                name="sidequest_revdue_outcome",
            ),
        ]
        indexes = [
            models.Index(fields=["attempt"], name="sidequest_revdue_attempt_idx"),
            models.Index(fields=["raised_at"], name="sidequest_revdue_raised_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class ReversalRejectionWaiver(models.Model):
    """Owner decision 13 (17 December 2026): an Admin's waiver, with a reason, of a `ReversalDue` whose filed
    reversal request ended REJECTED. Append-only; a trigger refuses a request that is not rejected."""

    due = models.OneToOneField(ReversalDue, on_delete=models.PROTECT, related_name="rejection_waiver")
    request_ref = models.CharField(max_length=16)
    waived_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    waived_at = models.DateTimeField()
    reason = models.TextField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(request_ref=""), name="sidequest_revwaiver_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.due_id}:{self.request_ref}"


class FirstCompletion(models.Model):
    """SC-9 / SQB-17: one row per participant, won by `ON CONFLICT DO NOTHING` on first approval."""

    participant = models.OneToOneField(ACCOUNT, primary_key=True, on_delete=models.PROTECT, related_name="+")
    attempt = models.ForeignKey(Attempt, on_delete=models.PROTECT, related_name="+", db_index=False)
    decided_at = models.DateTimeField()
    reward_posted = models.BooleanField(default=False, db_default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["attempt"], name="sidequest_firstcomp_attempt_key"),
        ]

    def __str__(self) -> str:
        return f"first:{self.participant_id}"


class AttemptNote(models.Model):
    """FR-SQ-41: append-only reviewer/proctor notes and evidence attachments."""

    attempt = models.ForeignKey(Attempt, on_delete=models.PROTECT, related_name="notes", db_index=False)
    flag = models.ForeignKey(
        ProctorFlag, null=True, blank=True, on_delete=models.PROTECT, related_name="notes", db_index=False
    )
    author = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    kind = models.CharField(max_length=24, choices=NoteKind.choices)
    text = models.TextField(blank=True, default="", db_default="")
    stored_file = models.ForeignKey(
        "files.StoredFile", null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=NoteKind.values), name="sidequest_note_kind"),
            models.CheckConstraint(
                condition=~Q(kind=NoteKind.EVIDENCE) | Q(stored_file__isnull=False),
                name="sidequest_note_evidence_file",
            ),
            models.CheckConstraint(
                condition=~Q(text="") | Q(stored_file__isnull=False),
                name="sidequest_note_non_empty",
            ),
        ]
        indexes = [
            models.Index(fields=["attempt", "created_at"], name="sidequest_note_attempt_idx"),
            models.Index(fields=["flag"], name="sidequest_note_flag_idx"),
            models.Index(fields=["stored_file"], name="sidequest_note_file_idx"),
        ]

    def __str__(self) -> str:
        return f"note:{self.pk}"


class ReviewDecision(models.Model):
    """Append-only history of reviewer and force-settle decisions on an attempt."""

    attempt = models.ForeignKey(Attempt, on_delete=models.PROTECT, related_name="decisions", db_index=False)
    decision = models.CharField(max_length=16, choices=ReviewDecisionKind.choices)
    reviewer = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    reason_code = models.CharField(max_length=64, blank=True, default="", db_default="")
    notes = models.TextField(blank=True, default="", db_default="")
    decided_at = models.DateTimeField()
    forced = models.BooleanField(default=False, db_default=False)
    threshold_unmet = models.CharField(max_length=64, blank=True, default="", db_default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(decision__in=ReviewDecisionKind.values), name="sidequest_decision_kind"
            ),
        ]
        indexes = [
            models.Index(fields=["attempt", "decided_at"], name="sidequest_dec_attempt_idx"),
            models.Index(fields=["reviewer"], name="sidequest_dec_reviewer_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.attempt_id}:{self.decision}"
