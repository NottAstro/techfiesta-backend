"""The tier's terms an attempt was made under (FR-CFG-15): an Admin's later edit of a tier changes neither the
reward nor the pass thresholds of an attempt that already exists.

Every tier save writes a `ConfigVersion` snapshot and every attempt records the version in force when it was
made. A tier not saved since then is read from its row; otherwise the terms are its latest snapshot at or
below the attempt's version."""

from __future__ import annotations

import copy
from decimal import Decimal

from .models import Attempt, ConfigVersion, DifficultyTier

_THRESHOLDS = ("min_score", "min_speed", "min_accuracy")


def tier_as_attempted(attempt: Attempt, tier: DifficultyTier) -> DifficultyTier:
    """An unsaved copy of `tier` with the reward and thresholds `attempt` was made under. Never save it."""
    saved = ConfigVersion.objects.filter(area="TIER", snapshot__tier__id=tier.pk)
    made_under = attempt.config_version_id
    if not saved.filter(version__gt=made_under).exists():
        return tier
    snapshot = (
        saved.filter(version__lte=made_under).order_by("-version").values_list("snapshot", flat=True).first()
    )
    if snapshot is None:
        return tier
    terms = snapshot["tier"]
    then = copy.copy(tier)
    then.reward_coins = int(terms["reward_coins"])
    for name in _THRESHOLDS:
        value = terms[name]
        setattr(then, name, None if value is None else Decimal(str(value)))
    return then
