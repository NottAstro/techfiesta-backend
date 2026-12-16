"""The limit-dimension registry (IC-5) and the evaluation of an attempt limit (FR-SQ-7 to 11; SQ-6, SQ-7,
SQB-4).

`register_dimension(name, fn, *, per_day)` adds a dimension. `fn(ctx) -> LimitResult(limit | None, used,
label)`. Every dimension runs inside the participant limit lock, over rows read under it, and the minimum
governs (FR-SQ-9): the binding dimension is the one with the fewest attempts remaining, and `details.limit`
carries its `label`. An approved override adds `extra_attempts` to every dimension registered `per_day=True`
and never to `FESTIVAL_TOTAL`.

4.8a registers `DAY`, `ACTIVITY`, `TIER`, `TIER_DAILY` (per day) and `FESTIVAL_TOTAL`; 4.8e registers
`MYSTERY_CONFIG` (per day). Every dimension counts the participant's attempts of the SAME activity, whatever
their state (FR-SQ-51c: a rejected result still counts): "Typing Quest 1/day, Mystery Quest 1/day, counted
separately" (FR-SQ-8). A rule with no activity applies to every activity.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field

from django.db.models import Q

from .models import (
    Attempt,
    AttemptLimitRule,
    AttemptOverride,
    DifficultyTier,
    ProposalState,
    QuestActivity,
    SideQuestSettings,
)

DAY = "DAY"
ACTIVITY = "ACTIVITY"
TIER = "TIER"
TIER_DAILY = "TIER_DAILY"
FESTIVAL_TOTAL = "FESTIVAL_TOTAL"
MYSTERY_CONFIG = "MYSTERY_CONFIG"


@dataclass(frozen=True)
class LimitResult:
    limit: int | None  # None: this dimension sets no limit
    used: int
    label: str


@dataclass
class LimitContext:
    """What every dimension reads. Built by `build_context` under the participant limit lock."""

    participant_id: int
    activity: QuestActivity
    tier: DifficultyTier | None  # None: the card's tier-independent view
    day: int
    settings: SideQuestSettings
    rules: list[AttemptLimitRule]  # APPROVED rules
    attempts: list[tuple[int, int]] = field(default_factory=list)  # (tier_id, festival_day) of every attempt
    extra: int = 0  # approved override attempts for (participant, activity, day)
    mystery_limit: int | None = None  # 4.8e: per-day MysteryQuestConfig.attempt_limit

    def for_tier(self, tier: DifficultyTier | None) -> LimitContext:
        """The same rows read for another tier (the card shows every tier)."""
        other = copy.copy(self)
        other.tier = tier
        return other

    def used_on_day(self) -> int:
        return sum(1 for _, day in self.attempts if day == self.day)

    def used_tier_on_day(self) -> int:
        if self.tier is None:
            return 0
        return sum(1 for tier_id, day in self.attempts if day == self.day and tier_id == self.tier.pk)

    def rule_for(self, dimension: str, *, tier: bool = False) -> AttemptLimitRule | None:
        """The applicable APPROVED rule: the activity-specific and the day-specific one beat the general
        one."""
        best: tuple[int, AttemptLimitRule] | None = None
        for rule in self.rules:
            if rule.dimension != dimension:
                continue
            if rule.activity_id not in (None, self.activity.pk):
                continue
            if tier and (self.tier is None or rule.tier_id != self.tier.pk):
                continue
            if rule.day_id not in (None, self.day):
                continue
            score = (rule.activity_id is not None) + 2 * (rule.day_id is not None)
            if best is None or score > best[0]:
                best = (score, rule)
        return best[1] if best else None


Dimension = Callable[[LimitContext], LimitResult]
_DIMENSIONS: dict[str, tuple[Dimension, bool]] = {}  # name -> (fn, per_day), in registration order


def register_dimension(name: str, fn: Dimension, *, per_day: bool) -> None:
    """Add (or replace) a dimension. Idempotent."""
    _DIMENSIONS[name] = (fn, per_day)


def unregister_dimension(name: str) -> None:
    _DIMENSIONS.pop(name, None)


def dimension_names() -> list[str]:
    return list(_DIMENSIONS)


def _day(ctx: LimitContext) -> LimitResult:
    rule = ctx.rule_for(DAY)
    limit = rule.limit if rule else ctx.settings.default_daily_limit
    return LimitResult(limit, ctx.used_on_day(), DAY)


def _activity(ctx: LimitContext) -> LimitResult:
    rule = ctx.rule_for(ACTIVITY)
    return LimitResult(rule.limit if rule else None, ctx.used_on_day(), ACTIVITY)


def _tier(ctx: LimitContext) -> LimitResult:
    rule = ctx.rule_for(TIER, tier=True)
    return LimitResult(rule.limit if rule else None, ctx.used_tier_on_day(), TIER)


def _tier_daily(ctx: LimitContext) -> LimitResult:
    return LimitResult(None if ctx.tier is None else ctx.tier.daily_limit, ctx.used_tier_on_day(), TIER_DAILY)


def _festival_total(ctx: LimitContext) -> LimitResult:
    caps = [ctx.settings.festival_total_cap] if ctx.settings.festival_total_cap is not None else []
    rule = ctx.rule_for(FESTIVAL_TOTAL)
    if rule is not None:
        caps.append(rule.limit)
    return LimitResult(min(caps) if caps else None, len(ctx.attempts), FESTIVAL_TOTAL)


def _mystery_config(ctx: LimitContext) -> LimitResult:
    return LimitResult(ctx.mystery_limit, ctx.used_on_day(), MYSTERY_CONFIG)


def register_defaults() -> None:
    register_dimension(DAY, _day, per_day=True)
    register_dimension(ACTIVITY, _activity, per_day=True)
    register_dimension(TIER, _tier, per_day=True)
    register_dimension(TIER_DAILY, _tier_daily, per_day=True)
    register_dimension(FESTIVAL_TOTAL, _festival_total, per_day=False)
    register_dimension(MYSTERY_CONFIG, _mystery_config, per_day=True)


@dataclass(frozen=True)
class Evaluation:
    """`binding` is the dimension with the fewest attempts left (the first registered on a tie)."""

    results: list[tuple[str, int | None, LimitResult]]  # (name, effective limit, raw result)
    remaining: int | None  # None: no dimension sets a limit
    binding: str | None
    used_today: int
    extra: int

    @property
    def blocked(self) -> bool:
        return self.remaining is not None and self.remaining <= 0


def build_context(
    *,
    participant_id: int,
    activity: QuestActivity,
    tier: DifficultyTier | None,
    day: int,
    mystery_limit: int | None = None,
) -> LimitContext:
    """Read the rows the dimensions need. Call under the participant's limit lock (SQ-6) and the
    `ConfigCounter` share lock: nothing here changes while they are held."""
    rules = list(
        AttemptLimitRule.objects.filter(state=ProposalState.APPROVED).filter(
            Q(activity_id=activity.pk) | Q(activity__isnull=True)
        )
    )
    extra = 0
    for override in AttemptOverride.objects.filter(
        participant_id=participant_id, activity_id=activity.pk, day_id=day, state=ProposalState.APPROVED
    ):
        extra += override.extra_attempts
    attempts = list(
        Attempt.objects.filter(participant_id=participant_id, activity_id=activity.pk).values_list(
            "tier_id", "festival_day"
        )
    )
    return LimitContext(
        participant_id=participant_id,
        activity=activity,
        tier=tier,
        day=day,
        settings=SideQuestSettings.objects.get(pk=1),
        rules=rules,
        attempts=attempts,
        extra=extra,
        mystery_limit=mystery_limit,
    )


def evaluate(ctx: LimitContext) -> Evaluation:
    results: list[tuple[str, int | None, LimitResult]] = []
    remaining: int | None = None
    binding: str | None = None
    for name, (fn, per_day) in _DIMENSIONS.items():
        result = fn(ctx)
        effective = None if result.limit is None else result.limit + (ctx.extra if per_day else 0)
        results.append((name, effective, result))
        if effective is None:
            continue
        left = effective - result.used
        if remaining is None or left < remaining:
            remaining, binding = left, result.label
    return Evaluation(
        results=results, remaining=remaining, binding=binding, used_today=ctx.used_on_day(), extra=ctx.extra
    )
