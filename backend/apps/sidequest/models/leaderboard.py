"""Daily SideQuest leaderboard configuration, day settlement and immutable standings (slice 4.8d).

See `docs/phase-4/4.8d-e-4.9-CP0-PLAN.md` §1 and SRS §7.11 (FR-SQ-59 to FR-SQ-66):
- `LeaderboardConfig` + `LeaderboardReward` store per-board prize, tie-break and minimum-participation
  rules (per activity + tier, or one combined board per activity).
- `DaySettlement` and `BoardStanding` are append-only once committed (database triggers for every role, plus
  REVOKE UPDATE, DELETE, TRUNCATE on the runtime role in `0004_leaderboards`).
- `BoardStanding` rows may only be inserted inside the same database transaction (`txid_current()`) that
  inserts their `DaySettlement`, and a deferred constraint trigger verifies `standing_count` matches.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from .attempts import Attempt
from .config import DifficultyTier, QuestActivity

ACCOUNT = settings.AUTH_USER_MODEL


class BoardScope(models.TextChoices):
    PER_TIER = "PER_TIER", "Per difficulty tier"
    COMBINED = "COMBINED", "Combined activity"


class TieBreaker(models.TextChoices):
    EARLIER_COMPLETION = "EARLIER_COMPLETION", "Earlier completion time"
    SHARED_RANK = "SHARED_RANK", "Shared rank"


class TiePayout(models.TextChoices):
    SHARE = "SHARE", "Split reward evenly (rounded up)"
    DUPLICATE = "DUPLICATE", "Full reward to each tied participant"


class SettlementMode(models.TextChoices):
    MANUAL = "MANUAL", "Manual staff settlement"
    AUTO = "AUTO", "Scheduled end-of-day settlement"


class LeaderboardConfig(models.Model):
    ref = models.CharField(max_length=11)  # LB-XXXXXXXX
    scope = models.CharField(max_length=12, choices=BoardScope.choices)
    activity = models.ForeignKey(QuestActivity, on_delete=models.PROTECT, related_name="+", db_index=False)
    tier = models.ForeignKey(
        DifficultyTier, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    prizes_enabled = models.BooleanField(default=False, db_default=False)
    rewarded_ranks = models.IntegerField(default=0, db_default=0)
    tie_breaker = models.CharField(
        max_length=24,
        choices=TieBreaker.choices,
        default=TieBreaker.EARLIER_COMPLETION,
        db_default=TieBreaker.EARLIER_COMPLETION,
    )
    tie_payout = models.CharField(
        max_length=16,
        choices=TiePayout.choices,
        default=TiePayout.SHARE,
        db_default=TiePayout.SHARE,
    )
    min_participation = models.IntegerField(default=1, db_default=1)
    settlement_local_time = models.TimeField(null=True, blank=True)
    version = models.IntegerField(default=1, db_default=1)
    updated_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_lbcfg_ref_key"),
            models.UniqueConstraint(
                fields=["activity", "tier"],
                condition=Q(tier__isnull=False),
                name="sidequest_lbcfg_tier_key",
            ),
            models.UniqueConstraint(
                fields=["activity"],
                condition=Q(tier__isnull=True),
                name="sidequest_lbcfg_comb_key",
            ),
            models.CheckConstraint(condition=Q(scope__in=BoardScope.values), name="sidequest_lbcfg_scope"),
            models.CheckConstraint(
                condition=Q(scope="PER_TIER", tier__isnull=False) | Q(scope="COMBINED", tier__isnull=True),
                name="sidequest_lbcfg_scope_tier",
            ),
            models.CheckConstraint(
                condition=Q(rewarded_ranks__gte=0, rewarded_ranks__lte=20), name="sidequest_lbcfg_ranks"
            ),
            models.CheckConstraint(
                condition=Q(tie_breaker__in=TieBreaker.values), name="sidequest_lbcfg_tie_breaker"
            ),
            models.CheckConstraint(
                condition=Q(tie_payout__in=TiePayout.values), name="sidequest_lbcfg_tie_payout"
            ),
            models.CheckConstraint(
                condition=Q(min_participation__gte=1, min_participation__lte=1000),
                name="sidequest_lbcfg_min_part",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="sidequest_lbcfg_version"),
        ]

    def __str__(self) -> str:
        return self.ref


class LeaderboardReward(models.Model):  # noqa: DJ008
    config = models.ForeignKey(
        LeaderboardConfig, on_delete=models.PROTECT, related_name="rewards", db_index=False
    )
    rank = models.IntegerField()
    coins = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["config", "rank"], name="sidequest_lbreward_rank_key"),
            models.CheckConstraint(condition=Q(rank__gte=1, rank__lte=20), name="sidequest_lbreward_rank"),
            models.CheckConstraint(
                condition=Q(coins__gte=1, coins__lte=1_000_000), name="sidequest_lbreward_coins"
            ),
        ]


class DaySettlement(models.Model):
    ref = models.CharField(max_length=11)  # DS-XXXXXXXX
    day = models.ForeignKey(
        "festival.FestivalDay",
        to_field="day_number",
        db_column="day_number",
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    settled_by = models.ForeignKey(
        ACCOUNT, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    settled_mode = models.CharField(max_length=8, choices=SettlementMode.choices)
    settled_at = models.DateTimeField(db_default=Now())
    standing_count = models.IntegerField(default=0)
    payout_count = models.IntegerField(default=0, db_default=0)
    payout_coins = models.BigIntegerField(default=0, db_default=0)
    txid = models.BigIntegerField(default=0, db_default=0)
    reason = models.TextField(blank=True, default="", db_default="")
    config_snapshot = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="sidequest_daysettle_ref_key"),
            models.UniqueConstraint(fields=["day"], name="sidequest_daysettle_day_key"),
            models.CheckConstraint(
                condition=Q(settled_mode__in=SettlementMode.values), name="sidequest_daysettle_mode"
            ),
            models.CheckConstraint(
                condition=Q(settled_mode="AUTO", settled_by__isnull=True)
                | Q(settled_mode="MANUAL", settled_by__isnull=False),
                name="sidequest_daysettle_actor_shape",
            ),
            models.CheckConstraint(
                condition=Q(standing_count__gte=0, payout_count__gte=0, payout_coins__gte=0),
                name="sidequest_daysettle_counts",
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class BoardStanding(models.Model):  # noqa: DJ008
    settlement = models.ForeignKey(
        DaySettlement, on_delete=models.PROTECT, related_name="standings", db_index=False
    )
    day = models.ForeignKey(
        "festival.FestivalDay",
        to_field="day_number",
        db_column="day_number",
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    activity = models.ForeignKey(QuestActivity, on_delete=models.PROTECT, related_name="+", db_index=False)
    scope = models.CharField(max_length=12, choices=BoardScope.choices)
    tier = models.ForeignKey(
        DifficultyTier, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    config = models.ForeignKey(
        LeaderboardConfig, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    config_version = models.IntegerField(default=1)
    rank = models.IntegerField()
    tied_count = models.IntegerField(default=1)
    attempt = models.ForeignKey(Attempt, on_delete=models.PROTECT, related_name="+", db_index=False)
    participant = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    accuracy = models.DecimalField(max_digits=5, decimal_places=2)
    time_taken_ms = models.BigIntegerField()
    completed_at = models.DateTimeField()
    reward_coins = models.BigIntegerField(default=0, db_default=0)
    reward_entry = models.ForeignKey(
        "ledger.LedgerEntry",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["settlement", "activity", "scope", "tier", "attempt"],
                condition=Q(tier__isnull=False),
                name="sidequest_standing_tier_att_key",
            ),
            models.UniqueConstraint(
                fields=["settlement", "activity", "scope", "attempt"],
                condition=Q(tier__isnull=True),
                name="sidequest_standing_comb_att_key",
            ),
            models.UniqueConstraint(fields=["reward_entry"], name="sidequest_standing_reward_key"),
            models.CheckConstraint(condition=Q(scope__in=BoardScope.values), name="sidequest_standing_scope"),
            models.CheckConstraint(
                condition=Q(scope="PER_TIER", tier__isnull=False) | Q(scope="COMBINED", tier__isnull=True),
                name="sidequest_standing_scope_tier",
            ),
            models.CheckConstraint(
                condition=Q(config_version__gte=1, rank__gte=1, tied_count__gte=1, reward_coins__gte=0),
                name="sidequest_standing_positive",
            ),
            models.CheckConstraint(
                condition=Q(reward_coins=0, reward_entry__isnull=True)
                | Q(reward_coins__gt=0, reward_entry__isnull=False),
                name="sidequest_standing_reward_shape",
            ),
        ]
        indexes = [
            models.Index(
                fields=["day", "activity", "scope", "tier", "rank"],
                name="sidequest_standing_board_idx",
            ),
            models.Index(fields=["settlement", "id"], name="sidequest_standing_settle_idx"),
            models.Index(fields=["attempt"], name="sidequest_standing_attempt_idx"),
        ]
