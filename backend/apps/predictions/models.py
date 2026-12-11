"""Prediction markets, outcomes and stakes (SRS section 9, section 16.2 PredictionMarket and Stake; slice 4.10
plan section 3; adoption `docs/phase-4/4.10-CP0-ADOPTION.md`).

* `Market` (FR-PRD-2): DRAFT, OPEN, CLOSED, SETTLED, VOIDED (SRS 9.3). A resolution (an outcome or a void) is
  declared once on a CLOSED market, applied one participant at a time, after which the market becomes SETTLED
  or VOIDED.
* `Outcome` (TB-27): one row per outcome with its own bonus rate, an integer `bonus_rate_x100` (0.01 to
  100.00).
* `Stake` (FR-PRD-8 to 13): one stake is one PREDICTION hold. It snapshots the outcome's rate and the market's
  `basis_version` (FR-PRD-4), and never changes except once, from ACTIVE to WON, LOST or RETURNED.

Every CHECK, trigger and composite foreign key is SQL in the migrations (`0001`, `0002`; TD-41 (a)); the
models
declare the columns, the named unique constraints and the indexes. Only `service.py` and `settlement.py` write
these tables.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now


class MarketState(models.TextChoices):
    DRAFT = "DRAFT"
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    SETTLED = "SETTLED"
    VOIDED = "VOIDED"


class Resolution(models.TextChoices):
    OUTCOME = "OUTCOME"
    VOID = "VOID"


class StakeState(models.TextChoices):
    ACTIVE = "ACTIVE"
    WON = "WON"
    LOST = "LOST"
    RETURNED = "RETURNED"


class Market(models.Model):
    ref = models.CharField(max_length=11)  # PM-XXXXXXXX, the public id
    event = models.ForeignKey("events.RegisterableEvent", on_delete=models.PROTECT, related_name="+")
    question = models.CharField(max_length=300)
    description = models.TextField()
    min_stake = models.BigIntegerField()
    max_stake = models.BigIntegerField()  # FR-PRD-11: the cumulative cap per participant on this market
    opens_at = models.DateTimeField()
    closes_at = models.DateTimeField()
    multiple_outcomes = models.BooleanField()  # FR-PRD-12
    exclude_registered = models.BooleanField()  # FR-PRD-14 (B-18: true by default)
    show_totals = models.BooleanField()  # FR-PRD-22
    state = models.CharField(max_length=7)
    basis_version = (
        models.IntegerField()
    )  # FR-PRD-16: bumped by every change of a rate before the first stake
    revision = models.IntegerField()  # the stale-write guard of the Admin routes
    created_by = models.ForeignKey("accounts.Account", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    opened_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True)
    closed_by = models.ForeignKey("accounts.Account", null=True, on_delete=models.PROTECT, related_name="+")
    resolution = models.CharField(max_length=7, null=True)  # noqa: DJ001  (NULL means "not declared")
    winning_outcome_id = models.BigIntegerField(null=True)  # composite FK in 0002
    resolution_reason = models.TextField()
    resolved_by = models.ForeignKey("accounts.Account", null=True, on_delete=models.PROTECT, related_name="+")
    resolved_at = models.DateTimeField(null=True)
    resolution_correlation_id = models.UUIDField(null=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="predictions_market_ref_key"),
            models.UniqueConstraint(fields=["id", "basis_version"], name="predictions_market_basis_key"),
            models.UniqueConstraint(fields=["id", "multiple_outcomes"], name="predictions_market_mode_key"),
        ]
        indexes = [
            models.Index(
                fields=["closes_at", "id"], condition=Q(state="OPEN"), name="predictions_market_due_idx"
            ),
            models.Index(
                fields=["id"],
                condition=Q(state="CLOSED", resolution__isnull=False),
                name="predictions_market_pending_idx",
            ),
            models.Index(fields=["event", "state"], name="predictions_market_event_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class Outcome(models.Model):
    market = models.ForeignKey(Market, on_delete=models.PROTECT, related_name="+")
    position = models.SmallIntegerField()  # 1 to 20: what the API calls `outcome`
    label = models.CharField(max_length=120)
    bonus_rate_x100 = models.IntegerField()  # 1 to 10,000: 0.01 to 100.00 (OD-07 (b), SD-120)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["market", "position"], name="predictions_outcome_position_key"),
            models.UniqueConstraint(fields=["market", "id"], name="predictions_outcome_market_key"),
            models.UniqueConstraint(
                fields=["market", "id", "bonus_rate_x100"], name="predictions_outcome_rate_key"
            ),
        ]
        # `predictions_outcome_label_key` (a unique index on `lower(label)`) is created in 0001.

    def __str__(self) -> str:
        return f"{self.market_id}:{self.position}"


class Stake(models.Model):
    ref = models.CharField(max_length=11)  # PS-XXXXXXXX
    market = models.ForeignKey(Market, on_delete=models.PROTECT, related_name="+")
    participant = models.ForeignKey("accounts.Account", on_delete=models.PROTECT, related_name="+")
    outcome = models.ForeignKey(Outcome, on_delete=models.PROTECT, related_name="+")
    amount = models.BigIntegerField()
    bonus_rate_x100 = models.IntegerField()  # the snapshot (FR-PRD-4); composite FK to the outcome in 0002
    basis_version = models.IntegerField()  # FR-PRD-16
    multiple_outcomes = models.BooleanField()  # copied so the exclusion constraint can read it (FR-PRD-12)
    state = models.CharField(max_length=8)
    hold_entry = models.ForeignKey("ledger.LedgerEntry", on_delete=models.PROTECT, related_name="+")
    resolution_entry = models.ForeignKey(
        "ledger.LedgerEntry", null=True, on_delete=models.PROTECT, related_name="+"
    )
    # SD-120 C2: one PREDICTION_BONUS per (participant, market), carried by that participant's first (lowest
    # id) winning stake. The other winning stakes keep both columns NULL.
    bonus_amount = models.BigIntegerField(null=True)
    bonus_entry = models.ForeignKey(
        "ledger.LedgerEntry", null=True, on_delete=models.PROTECT, related_name="+"
    )
    request_key = models.CharField(max_length=64)
    request_hash = models.CharField(max_length=64)
    correlation_id = models.UUIDField()
    placed_at = models.DateTimeField()
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="predictions_stake_ref_key"),
            models.UniqueConstraint(
                fields=["participant", "request_key"], name="predictions_stake_request_key"
            ),
            models.UniqueConstraint(fields=["hold_entry"], name="predictions_stake_hold_key"),
            models.UniqueConstraint(
                fields=["resolution_entry"],
                condition=Q(resolution_entry__isnull=False),
                name="predictions_stake_resolution_key",
            ),
            models.UniqueConstraint(
                fields=["bonus_entry"],
                condition=Q(bonus_entry__isnull=False),
                name="predictions_stake_bonus_key",
            ),
        ]
        indexes = [
            models.Index(
                fields=["market", "participant", "id"],
                condition=Q(state="ACTIVE"),
                name="predictions_stake_open_idx",
            ),
            models.Index(fields=["participant", "-placed_at", "-id"], name="predictions_stake_mine_idx"),
        ]
        # `predictions_stake_one_outcome` (the exclusion constraint) is created in 0001 (FR-PRD-12).

    def __str__(self) -> str:
        return self.ref
