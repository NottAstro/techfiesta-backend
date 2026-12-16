"""The attempt (slice 4.8a; IC-1, IC-2 of the plan). One class shared by 4.8a to 4.8e: each later slice adds
its own columns inside its own fenced block below, which the coordinator merges at integration. No slice
edits another slice's block.

Result, review and reward columns are not here: 4.8b adds the result fields, 4.8c the review and reward
fields (IC-2). The tier code and the quest type are read through `tier` and `activity`, never copied as text.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from .config import ConfigVersion, DifficultyTier, LabCheckIn, LabSession, QuestActivity, Terminal

ACCOUNT = settings.AUTH_USER_MODEL


class AttemptState(models.TextChoices):
    """The whole machine is in the plan's A.2.1; 4.8a writes STARTED and RESULT_PENDING only."""

    STARTED = "STARTED", "Started"
    RESULT_PENDING = "RESULT_PENDING", "Result pending"
    SUBMITTED = "SUBMITTED", "Submitted"
    UNDER_REVIEW = "UNDER_REVIEW", "Under review"
    FLAGGED = "FLAGGED", "Flagged"
    APPROVED = "APPROVED", "Approved"
    REWARDED = "REWARDED", "Rewarded"
    REJECTED = "REJECTED", "Rejected"
    DISQUALIFIED = "DISQUALIFIED", "Disqualified"


class ReviewDecisionKind(models.TextChoices):
    APPROVE = "APPROVE", "Approve"
    REJECT = "REJECT", "Reject"
    DISQUALIFY = "DISQUALIFY", "Disqualify"
    ESCALATE = "ESCALATE", "Escalate"


class Attempt(models.Model):
    ref = models.CharField(max_length=11)  # AT-XXXXXXXX
    participant = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    activity = models.ForeignKey(QuestActivity, on_delete=models.PROTECT, related_name="+", db_index=False)
    event = models.ForeignKey(
        "events.RegisterableEvent", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    session = models.ForeignKey(
        LabSession, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    checkin = models.ForeignKey(
        LabCheckIn, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    tier = models.ForeignKey(DifficultyTier, on_delete=models.PROTECT, related_name="+", db_index=False)
    terminal_assigned = models.ForeignKey(
        Terminal, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    external_handle = models.CharField(max_length=64, blank=True, default="")  # copied at start (FR-SQ-35a)
    operator = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    attempt_number_for_day = models.IntegerField()
    festival_day = models.IntegerField()  # IST, immutable (FR-SQ-12)
    state = models.CharField(max_length=16, choices=AttemptState.choices)
    started_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)  # set once (IC-2): the tie-break key of 4.8d
    config_version = models.ForeignKey(
        ConfigVersion, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    is_retrospective = models.BooleanField(default=False)
    retro_reason = models.TextField(blank=True, default="")
    retro_recorded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())

    # --- 4.8b fields ---
    result_file = models.ForeignKey(
        "sidequest.ResultFile", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    result_row = models.ForeignKey(
        "sidequest.ResultRow", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    terminal_reported = models.CharField(max_length=24, blank=True, default="", db_default="")
    score = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    speed = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    accuracy = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)  # 0 to 100
    time_taken_ms = models.IntegerField(null=True, blank=True)  # the ranking time (FR-SQ-62c)
    error_count = models.IntegerField(null=True, blank=True)
    external_result_id = models.CharField(max_length=64, blank=True, default="", db_default="")
    review_reason = models.CharField(max_length=64, blank=True, default="", db_default="")  # headline code
    review_reasons = models.JSONField(default=list, blank=True, db_default=[])  # every code, headline first
    submitted_at = models.DateTimeField(null=True, blank=True)  # the import or bind instant: never a rank key
    # --- 4.8c fields ---
    version = models.IntegerField(default=1, db_default=1)
    reviewed_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_decision = models.CharField(max_length=16, blank=True, default="", db_default="")
    review_notes = models.TextField(blank=True, default="", db_default="")
    reward_entry = models.ForeignKey(
        "ledger.LedgerEntry",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    first_completion_entry = models.ForeignKey(
        "ledger.LedgerEntry",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    is_first_completion = models.BooleanField(default=False, db_default=False)
    escalated_at = models.DateTimeField(null=True, blank=True)
    # --- 4.8e fields ---
    mystery_config = models.ForeignKey(
        "sidequest.MysteryQuestConfig",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    mystery_config_version = models.ForeignKey(
        "sidequest.MysteryQuestConfigVersion",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    activity_kind = models.CharField(max_length=24, blank=True, default="", db_default="")
    verification_method = models.CharField(max_length=16, blank=True, default="", db_default="")
    # CLUE: stores normalized HMAC digest of participant submission (never raw expected answer).
    answer_submitted = models.CharField(max_length=256, blank=True, default="", db_default="")
    mystery_photo = models.ForeignKey(
        "files.StoredFile",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_attempt_ref_key"),
            models.UniqueConstraint(
                fields=["terminal_assigned"],
                condition=Q(state="STARTED", terminal_assigned__isnull=False),
                name="sidequest_attempt_terminal_live",
            ),  # FR-SQ-22
            models.UniqueConstraint(
                fields=["participant"],
                condition=Q(state="STARTED"),
                name="sidequest_attempt_participant_live",
            ),  # SQ-5
            models.UniqueConstraint(
                fields=["participant", "activity", "festival_day", "attempt_number_for_day"],
                name="sidequest_attempt_number_key",
            ),
            models.CheckConstraint(
                condition=Q(state__in=AttemptState.values), name="sidequest_attempt_state"
            ),
            models.CheckConstraint(
                condition=Q(attempt_number_for_day__gte=1), name="sidequest_attempt_number"
            ),
            models.CheckConstraint(condition=Q(festival_day__gte=1), name="sidequest_attempt_day"),
            # A lab attempt has a session, a check-in and an assigned terminal;
            # retrospective or Mystery exempt.
            models.CheckConstraint(
                condition=Q(is_retrospective=True)
                | (Q(session__isnull=False) & Q(checkin__isnull=False) & Q(terminal_assigned__isnull=False))
                | Q(mystery_config__isnull=False),
                name="sidequest_attempt_lab_shape",
            ),
            models.CheckConstraint(
                condition=(Q(is_retrospective=False, retro_reason="", retro_recorded_at__isnull=True))
                | (Q(is_retrospective=True) & ~Q(retro_reason="") & Q(retro_recorded_at__isnull=False)),
                name="sidequest_attempt_retro_shape",
            ),
            # `completed_at` exists exactly once the attempt has left STARTED (a retrospective one is born
            # RESULT_PENDING, with the paper-recorded finish time).
            models.CheckConstraint(
                condition=Q(state="STARTED", completed_at__isnull=True)
                | (~Q(state="STARTED") & Q(completed_at__isnull=False)),
                name="sidequest_attempt_completed",
            ),
            # --- 4.8b: one result per attempt (FR-SQ-52, import half) and its shape ---
            models.UniqueConstraint(fields=["result_row"], name="sidequest_attempt_result_row_key"),
            models.CheckConstraint(
                condition=(
                    Q(
                        result_row__isnull=True,
                        result_file__isnull=True,
                        accuracy__isnull=True,
                        time_taken_ms__isnull=True,
                        submitted_at__isnull=True,
                    )
                    | Q(
                        result_row__isnull=False,
                        result_file__isnull=False,
                        accuracy__isnull=False,
                        time_taken_ms__isnull=False,
                        submitted_at__isnull=False,
                    )
                ),
                name="sidequest_attempt_result_shape",
            ),
            models.CheckConstraint(
                condition=~Q(state="SUBMITTED")
                | Q(result_row__isnull=False)
                | (Q(mystery_config__isnull=False) & ~Q(verification_method="FILE_IMPORT")),
                name="sidequest_attempt_submitted_result",
            ),
            models.CheckConstraint(
                condition=Q(accuracy__isnull=True) | (Q(accuracy__gte=0) & Q(accuracy__lte=100)),
                name="sidequest_attempt_accuracy",
            ),
            models.CheckConstraint(
                condition=Q(time_taken_ms__isnull=True) | Q(time_taken_ms__gt=0),
                name="sidequest_attempt_time",
            ),
            # --- 4.8c: optimistic version, reviewer & reward invariants ---
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_attempt_version"),
            models.UniqueConstraint(fields=["reward_entry"], name="sidequest_attempt_reward_entry_key"),
            models.UniqueConstraint(
                fields=["first_completion_entry"], name="sidequest_attempt_first_entry_key"
            ),
            models.CheckConstraint(
                condition=Q(review_decision="") | Q(review_decision__in=ReviewDecisionKind.values),
                name="sidequest_attempt_review_decision",
            ),
            models.CheckConstraint(
                condition=(Q(reviewed_by__isnull=True) & Q(reviewed_at__isnull=True))
                | (Q(reviewed_by__isnull=False) & Q(reviewed_at__isnull=False))
                | (
                    Q(reviewed_by__isnull=True)
                    & Q(reviewed_at__isnull=False)
                    & Q(mystery_config__isnull=False)
                    & Q(verification_method="IN_SYSTEM")
                ),
                name="sidequest_attempt_review_shape",
            ),
            # ED-15: APPROVED/REWARDED requires a human reviewer except IN_SYSTEM Mystery verification.
            models.CheckConstraint(
                condition=~Q(state__in=["APPROVED", "REWARDED"])
                | Q(reviewed_by__isnull=False)
                | (Q(mystery_config__isnull=False) & Q(verification_method="IN_SYSTEM")),
                name="sidequest_attempt_reviewer_required",
            ),
            models.CheckConstraint(
                condition=~Q(state="REWARDED")
                | (Q(reward_entry__isnull=False) | Q(first_completion_entry__isnull=False)),
                name="sidequest_attempt_rewarded_entry",
            ),
            models.CheckConstraint(
                condition=~Q(state="APPROVED")
                | (Q(reward_entry__isnull=True) & Q(first_completion_entry__isnull=True)),
                name="sidequest_attempt_approved_no_entry",
            ),
            # --- 4.8e: Mystery Quest invariants ---
            models.UniqueConstraint(fields=["mystery_photo"], name="sidequest_attempt_mqphoto_key"),
            models.UniqueConstraint(
                fields=["participant", "mystery_config"],
                condition=Q(mystery_config__isnull=False, activity_kind="SESSION_ATTENDANCE"),
                name="sidequest_attempt_mq_sess_once",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        mystery_config__isnull=True,
                        mystery_config_version__isnull=True,
                        activity_kind="",
                        verification_method="",
                        answer_submitted="",
                        mystery_photo__isnull=True,
                        terminal_assigned__isnull=False,
                    )
                    | Q(
                        mystery_config__isnull=False,
                        mystery_config_version__isnull=False,
                        activity_kind__in=[
                            "SPONSOR_BOOTH",
                            "CLUE",
                            "PHOTO",
                            "SESSION_ATTENDANCE",
                            "PHYSICAL",
                            "MANUAL",
                            "FILE_RESULT",
                        ],
                        verification_method__in=["IN_SYSTEM", "STAFF_VERIFIED", "FILE_IMPORT"],
                    )
                ),
                name="sidequest_attempt_mystery_shape",
            ),
            models.CheckConstraint(
                condition=Q(mystery_config__isnull=True)
                | (
                    (
                        Q(activity_kind__in=["CLUE", "SESSION_ATTENDANCE"], verification_method="IN_SYSTEM")
                        | Q(
                            activity_kind__in=["SPONSOR_BOOTH", "PHOTO", "PHYSICAL", "MANUAL"],
                            verification_method="STAFF_VERIFIED",
                        )
                        | Q(activity_kind="FILE_RESULT", verification_method="FILE_IMPORT")
                    )
                    & (Q(mystery_photo__isnull=True) | Q(activity_kind="PHOTO"))
                ),
                name="sidequest_attempt_mystery_pair",
            ),
        ]
        indexes = [
            models.Index(
                fields=["participant", "activity", "festival_day"], name="sidequest_attempt_pad_idx"
            ),
            models.Index(fields=["session", "state"], name="sidequest_attempt_session_idx"),
            models.Index(fields=["festival_day", "state"], name="sidequest_attempt_day_idx"),
            models.Index(fields=["terminal_assigned"], name="sidequest_attempt_terminal_idx"),
            models.Index(fields=["tier"], name="sidequest_attempt_tier_idx"),
            models.Index(fields=["state", "review_reason"], name="sidequest_attempt_review_idx"),
            models.Index(
                fields=["festival_day", "activity", "tier"],
                condition=Q(state__in=["APPROVED", "REWARDED"]),
                name="sidequest_att_lb_qual_idx",
            ),
            models.Index(fields=["mystery_config"], name="sidequest_attempt_mq_idx"),
            models.Index(fields=["mystery_photo"], name="sidequest_attempt_mqphoto_idx"),
        ]

    def __str__(self) -> str:
        return self.ref

    @property
    def quest_type(self) -> str:
        return self.activity.quest_type
