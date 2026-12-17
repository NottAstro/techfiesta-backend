"""Single reward-issuance path for SideQuest approvals (4.8c C.3, IC-7, SC-3 to SC-5, SC-9, SQB-17).

Runs inside the caller's `engine.run` transaction that ALREADY holds G0 (day lock shared), G1+G3
(`engine.lock` for the reviewer + participant) and G12 (the `Attempt` row `FOR NO KEY UPDATE`).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import connection

from apps.accounts.models import Account
from apps.core.errors import ErrorCode
from apps.ledger import engine
from apps.ledger.errors import LedgerRefusal
from apps.ledger.sources import Source
from apps.ledger.types import EntryType

from . import errors, hooks
from .models import (
    Attempt,
    AttemptState,
    DifficultyTier,
    FirstCompletion,
    ReviewDecisionKind,
    SideQuestSettings,
)
from .tier_terms import tier_as_attempted


@dataclass(frozen=True)
class RewardOutcome:
    attempt: Attempt
    reward_entry: engine.Entry | None
    first_completion_entry: engine.Entry | None
    is_first_completion: bool


def _claim_first_completion(
    *, participant_id: int, attempt_id: int, now: datetime, reward_posted: bool
) -> bool:
    """SQB-17 / SC-9: claim the participant's single festival-wide `FirstCompletion` row atomically
    `ON CONFLICT DO NOTHING`. Decided at the participant's first approval regardless of current setting."""
    table = connection.ops.quote_name(FirstCompletion._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {table} (participant_id, attempt_id, decided_at, reward_posted) "  # noqa: S608
            "VALUES (%s, %s, %s, %s) ON CONFLICT (participant_id) DO NOTHING RETURNING participant_id",
            [participant_id, attempt_id, now, reward_posted],
        )
        return cursor.fetchone() is not None


def _credit_entry(
    session: engine.Session,
    *,
    participant_id: int,
    amount: int,
    source: Source,
    correlation_id: uuid.UUID,
    reason: str,
) -> engine.Entry:
    """Post a `QUEST_REWARD` (OWN_EARN: requires an ACTIVE account, SD-115; maps refusal without signing out
    the reviewing staff member)."""
    try:
        return session.credit(
            participant=participant_id,
            type=EntryType.QUEST_REWARD,
            amount=amount,
            source=source,
            correlation_id=correlation_id,
            reason=reason,
        )
    except LedgerRefusal as refusal:
        if refusal.code == "ACCOUNT_NOT_ACTIVE":
            raise errors.not_active() from refusal
        raise errors.coded(ErrorCode.VALIDATION_FAILED, refusal.message, reason=refusal.code) from refusal


def issue_for_approved(
    *,
    session: engine.Session,
    attempt: Attempt,
    reviewer: Account | None,
    now: datetime,
    correlation_id: uuid.UUID,
    event_ref: str,
    file_ref: str = "",
    notes: str = "",
    by_human: bool = True,
) -> RewardOutcome:
    """Issue Base Coins for an approved attempt (`quest_attempt` + optional `quest_first` under the same
    correlation id), advance the attempt to `REWARDED` or `APPROVED`, and fire hooks (IC-3)."""
    if not connection.in_atomic_block:
        raise RuntimeError("issue_for_approved runs inside a locked transaction.")
    settings_row = SideQuestSettings.objects.get(pk=1)
    tier = tier_as_attempted(attempt, DifficultyTier.objects.get(pk=attempt.tier_id))
    if attempt.mystery_config_version_id is not None:
        from .models import MysteryQuestConfigVersion

        snap = MysteryQuestConfigVersion.objects.get(pk=attempt.mystery_config_version_id).snapshot
        reward_coins = int(snap["coin_reward"])  # the version this attempt was made under (FR-SQ-56b)
    else:
        reward_coins = tier.reward_coins
    first_bonus = settings_row.first_completion_reward_coins

    # SQB-17: win the participant's single FirstCompletion row now; rolls back cleanly if credit fails.
    won_first = _claim_first_completion(
        participant_id=attempt.participant_id,
        attempt_id=attempt.pk,
        now=now,
        reward_posted=first_bonus > 0,
    )

    ref_context = " ".join(part for part in (attempt.ref, event_ref, file_ref) if part)
    reward_entry: engine.Entry | None = None
    first_entry: engine.Entry | None = None

    if reward_coins > 0:
        reward_entry = _credit_entry(
            session,
            participant_id=attempt.participant_id,
            amount=reward_coins,
            source=Source("quest_attempt", attempt.ref),
            correlation_id=correlation_id,
            reason=f"SideQuest attempt reward ({ref_context})",
        )

    if won_first and first_bonus > 0:
        first_entry = _credit_entry(
            session,
            participant_id=attempt.participant_id,
            amount=first_bonus,
            source=Source("quest_first", str(attempt.participant_id)),
            correlation_id=correlation_id,
            reason=f"SideQuest first completion bonus ({ref_context})",
        )

    old_state = attempt.state
    new_state = (
        AttemptState.REWARDED
        if (reward_entry is not None or first_entry is not None)
        else AttemptState.APPROVED
    )
    attempt.state = new_state
    attempt.reviewed_by = reviewer
    attempt.reviewed_at = now
    attempt.review_decision = ReviewDecisionKind.APPROVE
    attempt.review_notes = notes
    attempt.reward_entry_id = reward_entry.id if reward_entry is not None else None
    attempt.first_completion_entry_id = first_entry.id if first_entry is not None else None
    attempt.is_first_completion = won_first
    attempt.version += 1
    attempt.save(
        update_fields=[
            "state",
            "reviewed_by",
            "reviewed_at",
            "review_decision",
            "review_notes",
            "reward_entry",
            "first_completion_entry",
            "is_first_completion",
            "version",
        ]
    )
    hooks.fire(hooks.ATTEMPT_STATE_CHANGED, attempt.pk, old_state, new_state)
    hooks.fire(hooks.ATTEMPT_APPROVED, attempt.pk, by_human=by_human)
    return RewardOutcome(
        attempt=attempt,
        reward_entry=reward_entry,
        first_completion_entry=first_entry,
        is_first_completion=won_first,
    )
