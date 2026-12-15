"""SideQuest configuration and lab tables (slice 4.8a; plan `docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md` A.2).

Every CHECK that needs more than a column comparison, every trigger and the privilege change of
`ConfigVersion` are SQL in `migrations/0001_initial.py`; schema tests prove each. No unique column uses
`unique=True`: every key has an explicit name (the integrity mapping). Nothing here names a vendor (FR-SQ-3a).
Only technical defaults are seeded; every festival value (a reward, a window, a limit) is the Admin's, set at
runtime (SQC-3).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Coalesce, Lower, Now

ACCOUNT = settings.AUTH_USER_MODEL


class QuestType(models.TextChoices):
    TYPING = "TYPING", "Typing"
    MYSTERY = "MYSTERY", "Mystery"


class TerminalStatus(models.TextChoices):
    AVAILABLE = "AVAILABLE", "Available"
    OUT_OF_SERVICE = "OUT_OF_SERVICE", "Out of service"


class Dimension(models.TextChoices):
    """Rule dimensions. `DAY`, `ACTIVITY` and `TIER` are per participant per day; `FESTIVAL_TOTAL` is per
    participant across the festival (SQB-4)."""

    DAY = "DAY", "Day"
    ACTIVITY = "ACTIVITY", "Activity"
    TIER = "TIER", "Tier"
    FESTIVAL_TOTAL = "FESTIVAL_TOTAL", "Festival total"


class ProposalState(models.TextChoices):
    PENDING_APPROVAL = "PENDING_APPROVAL", "Pending approval"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    SUPERSEDED = "SUPERSEDED", "Superseded"


class SideQuestSettings(models.Model):
    """The singleton (`id = 1`). Technical defaults only (A.2)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    default_daily_limit = models.IntegerField(default=1)  # FR-SQ-7
    festival_total_cap = models.IntegerField(null=True, blank=True)  # null = no cap (FR-SQ-8)
    result_upload_window_minutes = models.IntegerField(default=10)  # used by 4.8b; SQB-18 here
    lookup_limit_per_window = models.IntegerField(default=60)  # SD-40, SQ-8
    lookup_window_minutes = models.IntegerField(default=10)
    result_file_max_bytes = models.IntegerField(default=2 * 1024 * 1024)  # 4.8b
    result_file_max_rows = models.IntegerField(default=500)  # 4.8b
    evidence_max_bytes = models.IntegerField(default=5 * 1024 * 1024)  # 4.8c
    first_completion_reward_coins = models.IntegerField(default=0)  # 4.8c Admin-only (SQC-3)
    version = models.IntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="sidequest_settings_singleton"),
            models.CheckConstraint(
                condition=Q(default_daily_limit__gte=0, default_daily_limit__lte=100)
                & (
                    Q(festival_total_cap__isnull=True)
                    | Q(festival_total_cap__gte=0, festival_total_cap__lte=1000)
                )
                & Q(result_upload_window_minutes__gte=1, result_upload_window_minutes__lte=1440)
                & Q(lookup_limit_per_window__gte=1, lookup_limit_per_window__lte=10000)
                & Q(lookup_window_minutes__gte=1, lookup_window_minutes__lte=1440)
                & Q(result_file_max_bytes__gte=1)
                & Q(result_file_max_rows__gte=1)
                & Q(evidence_max_bytes__gte=1)
                & Q(first_completion_reward_coins__gte=0, first_completion_reward_coins__lte=1_000_000)
                & Q(version__gte=1),
                name="sidequest_settings_positive",
            ),
        ]

    def __str__(self) -> str:
        return "SideQuest settings"


class ConfigCounter(models.Model):
    """The head of the one global SideQuest configuration version (SQ-2). A mutable counter, so it is NOT part
    of the append-only `ConfigVersion`. A catalogue write takes it `FOR UPDATE`; a lab start `FOR SHARE`."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    version = models.IntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="sidequest_counter_singleton"),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_counter_positive"),
        ]

    def __str__(self) -> str:
        return f"SideQuest configuration version {self.version}"


class ConfigVersion(models.Model):
    """Append-only snapshot of the changed object (TB-49 trigger; `register_append_only`)."""

    version = models.IntegerField(primary_key=True)
    changed_by = models.ForeignKey(ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(db_default=Now())
    area = models.CharField(max_length=24)
    snapshot = models.JSONField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_cv_positive"),
            # Only the seeded version 1 has no author.
            models.CheckConstraint(
                condition=Q(changed_by__isnull=False) | Q(version=1), name="sidequest_cv_author"
            ),
        ]

    def __str__(self) -> str:
        return f"SideQuest config v{self.version}"


class QuestActivity(models.Model):
    quest_type = models.CharField(max_length=8, choices=QuestType.choices)
    event = models.ForeignKey(
        "events.RegisterableEvent", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    title = models.CharField(max_length=120)
    active = models.BooleanField(default=True)
    version = models.IntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quest_type__in=QuestType.values), name="sidequest_act_type"),
            models.CheckConstraint(condition=~Q(title=""), name="sidequest_act_title"),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_act_version"),
            models.UniqueConstraint(
                fields=["quest_type"], condition=Q(active=True), name="sidequest_act_one_active"
            ),  # SQB-2
        ]
        indexes = [models.Index(fields=["event"], name="sidequest_act_event_idx")]

    def __str__(self) -> str:
        return self.title


class DifficultyTier(models.Model):
    activity = models.ForeignKey(
        QuestActivity, on_delete=models.PROTECT, related_name="tiers", db_index=False
    )
    code = models.CharField(max_length=24)
    label = models.CharField(max_length=60)
    sort = models.IntegerField(default=0)
    reward_coins = models.IntegerField(default=0)  # Admin-only to set (SQB-3); 0 until an Admin does
    daily_limit = models.IntegerField(null=True, blank=True)  # FR-SQ-25
    min_score = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)  # FR-SQ-51b
    min_speed = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    min_accuracy = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    active = models.BooleanField(default=True)
    version = models.IntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["activity", "code"], name="sidequest_tier_code_key"),
            models.CheckConstraint(
                condition=Q(reward_coins__gte=0, reward_coins__lte=1_000_000), name="sidequest_tier_reward"
            ),
            models.CheckConstraint(
                condition=Q(daily_limit__isnull=True) | Q(daily_limit__gte=0, daily_limit__lte=100),
                name="sidequest_tier_daily_limit",
            ),
            models.CheckConstraint(
                condition=Q(min_score__isnull=True) | Q(min_score__gte=0), name="sidequest_tier_min_score"
            ),
            models.CheckConstraint(
                condition=Q(min_speed__isnull=True) | Q(min_speed__gte=0), name="sidequest_tier_min_speed"
            ),
            models.CheckConstraint(
                condition=Q(min_accuracy__isnull=True) | Q(min_accuracy__gte=0, min_accuracy__lte=100),
                name="sidequest_tier_min_accuracy",
            ),
            models.CheckConstraint(condition=~Q(label=""), name="sidequest_tier_label"),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_tier_version"),
        ]

    def __str__(self) -> str:
        return f"{self.activity_id}:{self.code}"


class Terminal(models.Model):
    """ "Occupied" is derived from a `STARTED` attempt and never stored (SQ-3)."""

    code = models.CharField(max_length=24)
    label = models.CharField(max_length=60, blank=True, default="")
    status = models.CharField(max_length=16, choices=TerminalStatus.choices, default=TerminalStatus.AVAILABLE)
    version = models.IntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code"], name="sidequest_terminal_code_key"),
            models.CheckConstraint(
                condition=Q(status__in=TerminalStatus.values), name="sidequest_terminal_status"
            ),
            models.CheckConstraint(condition=~Q(code=""), name="sidequest_terminal_code_set"),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_terminal_version"),
        ]

    def __str__(self) -> str:
        return self.code


class LabDayWindow(models.Model):  # noqa: DJ008  (an internal row: no display name)
    """No row means the lab is closed that day (SQ-4, fail closed)."""

    day = models.ForeignKey(
        "festival.FestivalDay",
        to_field="day_number",
        db_column="day_number",
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    opens_local = models.TimeField()
    closes_local = models.TimeField()
    version = models.IntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["day"], name="sidequest_window_day_key"),
            models.CheckConstraint(
                condition=Q(opens_local__lt=F("closes_local")), name="sidequest_window_order"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_window_version"),
        ]


class LabSession(models.Model):
    ref = models.CharField(max_length=11)  # LS-XXXXXXXX
    activity = models.ForeignKey(QuestActivity, on_delete=models.PROTECT, related_name="+", db_index=False)
    day = models.ForeignKey(
        "festival.FestivalDay",
        to_field="day_number",
        db_column="day_number",
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    label = models.CharField(max_length=80)
    opened_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    opened_at = models.DateTimeField(db_default=Now())
    closed_by = models.ForeignKey(ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_session_ref_key"),
            models.CheckConstraint(
                condition=(Q(closed_by__isnull=True) & Q(closed_at__isnull=True))
                | (Q(closed_by__isnull=False) & Q(closed_at__isnull=False)),
                name="sidequest_session_close_complete",
            ),
            models.CheckConstraint(condition=~Q(label=""), name="sidequest_session_label"),
        ]
        indexes = [
            models.Index(fields=["day", "id"], name="sidequest_session_day_idx"),
            models.Index(fields=["activity"], name="sidequest_session_act_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class AttemptLimitRule(models.Model):  # noqa: DJ008  (an internal row: no display name)
    dimension = models.CharField(max_length=16, choices=Dimension.choices)
    activity = models.ForeignKey(
        QuestActivity, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    tier = models.ForeignKey(
        DifficultyTier, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    day = models.ForeignKey(
        "festival.FestivalDay",
        to_field="day_number",
        db_column="day_number",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    limit = models.IntegerField()
    state = models.CharField(max_length=16, choices=ProposalState.choices)
    proposed_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    proposed_at = models.DateTimeField(db_default=Now())
    proposal_reason = models.TextField()
    decided_by = models.ForeignKey(ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(dimension__in=Dimension.values), name="sidequest_rule_dimension"
            ),
            models.CheckConstraint(condition=Q(state__in=ProposalState.values), name="sidequest_rule_state"),
            models.CheckConstraint(condition=Q(limit__gte=0, limit__lte=1000), name="sidequest_rule_limit"),
            # The shape of each dimension: DAY names a day; TIER a tier (and the tier's own activity, so no
            # activity); ACTIVITY an activity; FESTIVAL_TOTAL optionally an activity and never a tier or day.
            models.CheckConstraint(
                condition=(
                    Q(dimension="DAY", day__isnull=False, tier__isnull=True)
                    | Q(dimension="ACTIVITY", activity__isnull=False, tier__isnull=True)
                    | Q(dimension="TIER", tier__isnull=False, activity__isnull=True)
                    | Q(dimension="FESTIVAL_TOTAL", tier__isnull=True, day__isnull=True)
                ),
                name="sidequest_rule_shape",
            ),
            models.CheckConstraint(
                condition=(Q(state="PENDING_APPROVAL", decided_by__isnull=True, decided_at__isnull=True))
                | Q(
                    state__in=["APPROVED", "REJECTED", "SUPERSEDED"],
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                ),
                name="sidequest_rule_decision",
            ),
            models.UniqueConstraint(
                F("dimension"),
                Coalesce(F("activity"), 0),
                Coalesce(F("tier"), 0),
                Coalesce(F("day"), 0),
                condition=Q(state="APPROVED"),
                name="sidequest_rule_one_approved",
            ),
        ]
        indexes = [models.Index(fields=["state", "id"], name="sidequest_rule_state_idx")]


class AttemptOverride(models.Model):  # noqa: DJ008  (an internal row: no display name)
    participant = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    activity = models.ForeignKey(QuestActivity, on_delete=models.PROTECT, related_name="+", db_index=False)
    day = models.ForeignKey(
        "festival.FestivalDay",
        to_field="day_number",
        db_column="day_number",
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    extra_attempts = models.IntegerField()
    reason = models.TextField()
    state = models.CharField(max_length=16, choices=ProposalState.choices)
    requested_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(db_default=Now())
    decided_by = models.ForeignKey(ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(extra_attempts__gte=1, extra_attempts__lte=3), name="sidequest_ovr_extra"
            ),
            models.CheckConstraint(condition=Q(state__in=ProposalState.values), name="sidequest_ovr_state"),
            models.CheckConstraint(condition=~Q(reason=""), name="sidequest_ovr_reason"),
            models.CheckConstraint(
                condition=(Q(state="PENDING_APPROVAL", decided_by__isnull=True, decided_at__isnull=True))
                | Q(
                    state__in=["APPROVED", "REJECTED", "SUPERSEDED"],
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                ),
                name="sidequest_ovr_decision",
            ),
        ]
        indexes = [
            models.Index(fields=["participant", "activity", "day"], name="sidequest_ovr_lookup_idx"),
            models.Index(fields=["state", "id"], name="sidequest_ovr_state_idx"),
        ]


class ExternalHandle(models.Model):  # noqa: DJ008  (an internal row: no display name)
    """FR-SQ-35c, ED-16: one handle per participant, case-insensitively unique. History is in audit rows."""

    participant = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    handle = models.CharField(max_length=64)
    set_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    set_at = models.DateTimeField(db_default=Now())
    version = models.IntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["participant"], name="sidequest_handle_participant_key"),
            models.UniqueConstraint(Lower("handle"), name="sidequest_handle_unique_ci"),
            models.CheckConstraint(condition=~Q(handle=""), name="sidequest_handle_set"),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_handle_version"),
        ]


class LabCheckIn(models.Model):  # noqa: DJ008  (an internal row: no display name)
    ref = models.CharField(max_length=11)  # LC-XXXXXXXX
    session = models.ForeignKey(LabSession, on_delete=models.PROTECT, related_name="+", db_index=False)
    participant = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    registration = models.ForeignKey(
        "registrations.Registration", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    operator = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    checked_in_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_checkin_ref_key"),
            models.UniqueConstraint(fields=["session", "participant"], name="sidequest_checkin_once"),
        ]
        indexes = [models.Index(fields=["participant"], name="sidequest_checkin_part_idx")]


class ParticipantLimitLock(models.Model):  # noqa: DJ008  (an internal row: no display name)
    """SQ-6: the mutex row that serialises every limit check for one participant. It holds NO count."""

    participant = models.OneToOneField(ACCOUNT, primary_key=True, on_delete=models.PROTECT, related_name="+")
