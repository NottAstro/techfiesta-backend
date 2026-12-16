"""Mystery Quest configuration and append-only version snapshots (slice 4.8e; SRS §7.10, §16.2;
FR-SQ-54..58, FR-DATA-11a..11c).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Now

from .config import DifficultyTier, QuestActivity

ACCOUNT = settings.AUTH_USER_MODEL


class MysteryActivityKind(models.TextChoices):
    SPONSOR_BOOTH = "SPONSOR_BOOTH", "Sponsor booth visit"
    CLUE = "CLUE", "Clue-solving task"
    PHOTO = "PHOTO", "Photo submission"
    SESSION_ATTENDANCE = "SESSION_ATTENDANCE", "Session attendance"
    PHYSICAL = "PHYSICAL", "Physical activity"
    MANUAL = "MANUAL", "Manual staff verification"
    FILE_RESULT = "FILE_RESULT", "Excel or file-based result submission"


class MysteryVerificationMethod(models.TextChoices):
    IN_SYSTEM = "IN_SYSTEM", "In-system automatic"
    STAFF_VERIFIED = "STAFF_VERIFIED", "Staff verified"
    FILE_IMPORT = "FILE_IMPORT", "File import"


KIND_TO_METHOD: dict[str, MysteryVerificationMethod] = {
    MysteryActivityKind.SPONSOR_BOOTH.value: MysteryVerificationMethod.STAFF_VERIFIED,
    MysteryActivityKind.CLUE.value: MysteryVerificationMethod.IN_SYSTEM,
    MysteryActivityKind.PHOTO.value: MysteryVerificationMethod.STAFF_VERIFIED,
    MysteryActivityKind.SESSION_ATTENDANCE.value: MysteryVerificationMethod.IN_SYSTEM,
    MysteryActivityKind.PHYSICAL.value: MysteryVerificationMethod.STAFF_VERIFIED,
    MysteryActivityKind.MANUAL.value: MysteryVerificationMethod.STAFF_VERIFIED,
    MysteryActivityKind.FILE_RESULT.value: MysteryVerificationMethod.FILE_IMPORT,
}


class MysteryConfigState(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    PENDING_APPROVAL = "PENDING_APPROVAL", "Pending approval"
    APPROVED = "APPROVED", "Approved"
    ACTIVE = "ACTIVE", "Active"
    RETIRED = "RETIRED", "Retired"


class MysteryQuestConfig(models.Model):
    """Per-day Mystery Quest definition with Admin-approval gate and versioning (FR-SQ-55..58)."""

    ref = models.CharField(max_length=11)  # MQ-XXXXXXXX
    activity = models.ForeignKey(QuestActivity, on_delete=models.PROTECT, related_name="+", db_index=False)
    festival_day = models.IntegerField()
    title = models.CharField(max_length=120)
    description = models.TextField()
    level = models.ForeignKey(DifficultyTier, on_delete=models.PROTECT, related_name="+", db_index=False)
    opens_local = models.TimeField()
    closes_local = models.TimeField()
    attempt_limit = models.IntegerField(null=True, blank=True)
    eligibility_rules = models.JSONField(default=dict, blank=True, db_default={})
    completion_rules = models.JSONField(default=dict, blank=True, db_default={})
    evidence_required = models.BooleanField(default=False, db_default=False)
    evidence_constraints = models.JSONField(default=dict, blank=True, db_default={})
    activity_kind = models.CharField(max_length=24, choices=MysteryActivityKind.choices)
    verification_method = models.CharField(max_length=16, choices=MysteryVerificationMethod.choices)
    # CLUE only: keyed HMAC-SHA-256 hex digest of normalized expected answer. Never exposed via API.
    expected_answer_digest = models.CharField(max_length=64, blank=True, default="", db_default="")
    # SESSION_ATTENDANCE only: event whose check-in completes the quest.
    target_event = models.ForeignKey(
        "events.RegisterableEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    coin_reward = models.IntegerField()
    version = models.IntegerField(default=1, db_default=1)
    state = models.CharField(
        max_length=16,
        choices=MysteryConfigState.choices,
        default=MysteryConfigState.DRAFT,
        db_default=MysteryConfigState.DRAFT,
    )
    created_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    submitted_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True, default="", db_default="")
    activated_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    activated_at = models.DateTimeField(null=True, blank=True)
    retired_by = models.ForeignKey(ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    retired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_mq_ref_key"),
            models.UniqueConstraint(
                fields=["festival_day"],
                condition=Q(state="ACTIVE"),
                name="sidequest_mq_one_active",
            ),
            models.CheckConstraint(condition=Q(festival_day__gte=1), name="sidequest_mq_day"),
            models.CheckConstraint(condition=~Q(title=""), name="sidequest_mq_title"),
            models.CheckConstraint(
                condition=Q(opens_local__lt=F("closes_local")), name="sidequest_mq_window"
            ),
            models.CheckConstraint(
                condition=Q(coin_reward__gte=1, coin_reward__lte=1_000_000),
                name="sidequest_mq_reward",
            ),
            models.CheckConstraint(
                condition=Q(attempt_limit__isnull=True) | Q(attempt_limit__gte=1, attempt_limit__lte=100),
                name="sidequest_mq_limit",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_mq_version"),
            models.CheckConstraint(
                condition=Q(activity_kind__in=MysteryActivityKind.values),
                name="sidequest_mq_kind",
            ),
            models.CheckConstraint(
                condition=Q(verification_method__in=MysteryVerificationMethod.values),
                name="sidequest_mq_method",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(activity_kind__in=["CLUE", "SESSION_ATTENDANCE"], verification_method="IN_SYSTEM"))
                    | (
                        Q(
                            activity_kind__in=["SPONSOR_BOOTH", "PHOTO", "PHYSICAL", "MANUAL"],
                            verification_method="STAFF_VERIFIED",
                        )
                    )
                    | (Q(activity_kind="FILE_RESULT", verification_method="FILE_IMPORT"))
                ),
                name="sidequest_mq_kind_method",
            ),
            models.CheckConstraint(
                condition=(~Q(activity_kind="CLUE") & Q(expected_answer_digest=""))
                | (Q(activity_kind="CLUE") & Q(expected_answer_digest__regex=r"^[0-9a-f]{64}$")),
                name="sidequest_mq_clue_digest",
            ),
            models.CheckConstraint(
                condition=(~Q(activity_kind="SESSION_ATTENDANCE") & Q(target_event__isnull=True))
                | (Q(activity_kind="SESSION_ATTENDANCE") & Q(target_event__isnull=False)),
                name="sidequest_mq_session_event",
            ),
            models.CheckConstraint(
                condition=Q(state__in=MysteryConfigState.values),
                name="sidequest_mq_state",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        state__in=["DRAFT", "PENDING_APPROVAL"],
                        approved_by__isnull=True,
                        approved_at__isnull=True,
                        activated_by__isnull=True,
                        activated_at__isnull=True,
                        retired_by__isnull=True,
                        retired_at__isnull=True,
                    )
                    | Q(
                        state="APPROVED",
                        approved_by__isnull=False,
                        approved_at__isnull=False,
                        retired_by__isnull=True,
                        retired_at__isnull=True,
                    )
                    | Q(
                        state="ACTIVE",
                        approved_by__isnull=False,
                        approved_at__isnull=False,
                        activated_by__isnull=False,
                        activated_at__isnull=False,
                        retired_by__isnull=True,
                        retired_at__isnull=True,
                    )
                    | Q(
                        state="RETIRED",
                        approved_by__isnull=False,
                        approved_at__isnull=False,
                        retired_by__isnull=False,
                        retired_at__isnull=False,
                    )
                ),
                name="sidequest_mq_approval_shape",
            ),
        ]
        indexes = [
            models.Index(fields=["festival_day", "state"], name="sidequest_mq_day_state_idx"),
            models.Index(fields=["target_event", "festival_day"], name="sidequest_mq_target_event_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.ref} (day {self.festival_day})"


class MysteryQuestConfigVersion(models.Model):
    """Append-only version snapshot of `MysteryQuestConfig` (TB-49; FR-SQ-56b, FR-DATA-11b)."""

    config = models.ForeignKey(
        MysteryQuestConfig, on_delete=models.PROTECT, related_name="versions", db_index=False
    )
    version = models.IntegerField()
    snapshot = models.JSONField()
    changed_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["config", "version"], name="sidequest_mqv_config_ver_key"),
            models.UniqueConstraint(fields=["id", "config"], name="sidequest_mqv_id_config_key"),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_mqv_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.config_id}:v{self.version}"
