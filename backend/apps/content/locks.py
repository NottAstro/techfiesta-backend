"""The 4.2a level of the merged lock order: G6a, content rows (plan §10; extends 4.3 plan §10.1, 4.15a §6.1).

G6a sits between G6 and G7. Within it the order is the tier, then the owner row (sponsor, speaker or FAQ
entry), then its image, and one owner row per transaction. It is never combined with G4 to G6 or G7 and above,
except the implicit foreign-key `KEY SHARE` on a speaker's event (G8, at insert or commit). Every transaction
takes G1 first (the actor, `FOR SHARE`, `current_actor(..., lock="share")`), then plain reads, then these.

The statements are `events.locks.lock_rows` (one explicit statement per key, followed by an ordinary read in a
new statement, because Django's `select_for_update` has no `FOR SHARE`). The two hooks below are no-ops that
race tests replace to pause a holder (the pattern of `events.locks.after_advisory`)."""

from __future__ import annotations

from apps.events.locks import NO_KEY_UPDATE, SHARE, UPDATE, lock_rows

from .models import FaqEntry, Speaker, Sponsor, SponsorTier

__all__ = [
    "NO_KEY_UPDATE",
    "SHARE",
    "UPDATE",
    "after_owner_locked",
    "after_tier_locked",
    "lock_owner",
    "lock_tier",
]


def after_tier_locked() -> None:
    """Called after a tier lock was granted (create or move: `FOR SHARE`; delete: `FOR UPDATE`). A no-op."""


def after_owner_locked() -> None:
    """Called after an owner row lock was granted. A no-op; race tests replace it."""


def lock_tier(tier_id: int, mode: str) -> SponsorTier | None:
    """G6a: the tier, read after the lock in a new statement; None when it no longer exists."""
    if not lock_rows(SponsorTier, [tier_id], mode):
        return None
    after_tier_locked()
    return SponsorTier.objects.filter(pk=tier_id).first()


def lock_owner(model: type[Sponsor] | type[Speaker] | type[FaqEntry], pk: int, mode: str):
    """G6a: the owner row, read after the lock; None when it no longer exists."""
    if not lock_rows(model, [pk], mode):
        return None
    after_owner_locked()
    return model.objects.filter(pk=pk).first()
