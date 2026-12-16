"""SideQuest day settlement engine, blocker assessment and scheduled close-out (slice 4.8d).

Lock order (LB-06, §E.1):
  G0  `locks.day_lock(day_number, shared=False)` (exclusive day lock; serialises with every lab start,
      import, bind, flag and review for that day)
  G1 + G3  `engine.lock(participants=sorted_paying_pids, actor=...)` (or `lock_actor` when no payouts)
  G12 `locks.lock_leaderboard_configs(config_ids, locks.SHARE)` ascending id
  Then insert `DaySettlement`, issue `LEADERBOARD_REWARD` credits, bulk-insert `BoardStanding` rows,
  and audit `SIDEQUEST_DAY_SETTLED`.

Settlement refuses (409) when any unresolved `ProctorFlag` exists on any attempt of the day (regardless
of attempt state, LB-05 / H4), any `FLAGGED` attempt exists for the day, or any `STARTED`/`RESULT_PENDING`
attempt is recent (<= 60 minutes old, LB-14). Older `STARTED`/`RESULT_PENDING` attempts are excluded and
listed without blocking.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db import transaction
from django.db.models import Q

from apps.accounts.models import Account, AccountState, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError
from apps.events.scope import lock_actor
from apps.festival.models import FestivalDay, PlatformSettings
from apps.ledger import engine
from apps.ledger.sources import Source
from apps.ledger.types import EntryType

from . import clock, errors, leaderboard, locks, refs
from .models import (
    Attempt,
    AttemptState,
    BoardScope,
    BoardStanding,
    DaySettlement,
    LeaderboardConfig,
    ProctorFlag,
    SettlementMode,
    TieBreaker,
    TiePayout,
)

INCOMPLETE_BLOCK_WINDOW = timedelta(minutes=60)


@dataclass(frozen=True)
class BlockerAssessment:
    unresolved_flag_refs: tuple[str, ...]
    flagged_attempt_refs: tuple[str, ...]
    unreviewed_submitted_refs: tuple[str, ...]
    recent_incomplete_refs: tuple[str, ...]
    excluded_incomplete_refs: tuple[str, ...]
    held_refs: tuple[str, ...] = ()

    @property
    def can_settle(self) -> bool:
        return not (
            self.unresolved_flag_refs
            or self.flagged_attempt_refs
            or self.unreviewed_submitted_refs
            or self.recent_incomplete_refs
        )

    def as_json(self) -> dict[str, Any]:
        return {
            "unresolved_flags": list(self.unresolved_flag_refs),
            "flagged_attempts": list(self.flagged_attempt_refs),
            "unreviewed_submitted": list(self.unreviewed_submitted_refs),
            "recent_incomplete": list(self.recent_incomplete_refs),
            "excluded_incomplete": list(self.excluded_incomplete_refs),
            "held": list(self.held_refs),
        }


@dataclass(frozen=True)
class SettleOutcome:
    settlement: DaySettlement
    replayed: bool
    excluded_incomplete: tuple[str, ...]


class _BusyDaySkip(Exception):
    pass


class _BlockedError(Exception):
    def __init__(self, api_error: ApiError, code: str, details: dict[str, Any]) -> None:
        self.api_error = api_error
        self.code = code
        self.details = details


def assess_day_blockers(day_number: int, *, now: datetime) -> BlockerAssessment:
    """Evaluate all settlement blockers (LB-05 / H4 / LB-14) for `day_number`."""
    open_flags = tuple(
        ProctorFlag.objects.filter(attempt__festival_day=day_number, resolution__isnull=True)
        .order_by("created_at", "id")
        .values_list("ref", flat=True)[:50]
    )
    flagged_attempt_ids = set(
        Attempt.objects.filter(festival_day=day_number, state=AttemptState.FLAGGED).values_list(
            "id", flat=True
        )
    )
    under_review_active_ids = set(
        Attempt.objects.filter(
            festival_day=day_number,
            state=AttemptState.UNDER_REVIEW,
            participant__state=AccountState.ACTIVE,
        ).values_list("id", flat=True)
    )
    flagged_attempts = tuple(
        Attempt.objects.filter(pk__in=(flagged_attempt_ids | under_review_active_ids))
        .order_by("id")
        .values_list("ref", flat=True)[:50]
    )
    unreviewed_submitted = tuple(
        Attempt.objects.filter(
            festival_day=day_number,
            state=AttemptState.SUBMITTED,
            participant__state=AccountState.ACTIVE,
        )
        .order_by("id")
        .values_list("ref", flat=True)[:50]
    )
    held = tuple(
        Attempt.objects.filter(
            festival_day=day_number,
            state__in=[AttemptState.SUBMITTED, AttemptState.UNDER_REVIEW],
        )
        .exclude(participant__state=AccountState.ACTIVE)
        .exclude(pk__in=ProctorFlag.objects.filter(resolution__isnull=True).values("attempt_id"))
        .order_by("id")
        .values_list("ref", flat=True)
        .distinct()[:50]
    )
    cutoff = now - INCOMPLETE_BLOCK_WINDOW
    recent_incomplete: list[str] = []
    excluded_incomplete: list[str] = []
    for ref, started_at, completed_at in (
        Attempt.objects.filter(
            festival_day=day_number,
            state__in=[AttemptState.STARTED, AttemptState.RESULT_PENDING],
        )
        .order_by("id")
        .values_list("ref", "started_at", "completed_at")
    ):
        anchor = completed_at or started_at
        if anchor is not None and anchor > cutoff:
            recent_incomplete.append(ref)
        else:
            excluded_incomplete.append(ref)

    return BlockerAssessment(
        unresolved_flag_refs=open_flags,
        flagged_attempt_refs=flagged_attempts,
        unreviewed_submitted_refs=unreviewed_submitted,
        recent_incomplete_refs=tuple(recent_incomplete[:50]),
        excluded_incomplete_refs=tuple(excluded_incomplete[:50]),
        held_refs=held,
    )


def _blocker_error(assessment: BlockerAssessment) -> tuple[ApiError, str]:
    if assessment.unresolved_flag_refs or assessment.flagged_attempt_refs:
        return (
            errors.day_settlement_blocked(
                "UNRESOLVED_FLAGS",
                "Cannot settle day while unresolved Proctor flags remain.",
                details=assessment.as_json(),
            ),
            "UNRESOLVED_FLAGS",
        )
    if assessment.unreviewed_submitted_refs:
        return (
            errors.day_settlement_blocked(
                "SUBMITTED_UNREVIEWED",
                "Cannot settle day while unreviewed SUBMITTED attempts of active participants remain.",
                details=assessment.as_json(),
            ),
            "SUBMITTED_UNREVIEWED",
        )
    return (
        errors.day_settlement_blocked(
            "INCOMPLETE_ATTEMPTS_IN_PROGRESS",
            "Cannot settle day while recent STARTED or RESULT_PENDING attempts are still active.",
            details=assessment.as_json(),
        ),
        "INCOMPLETE_ATTEMPTS_IN_PROGRESS",
    )


def _new_settlement_ref() -> str:
    for _ in range(10):
        candidate = refs.new_ref(refs.DAY_SETTLEMENT)
        if not DaySettlement.objects.filter(ref=candidate).exists():
            return candidate
    raise RuntimeError("Could not allocate unique DS reference.")


def _plan_boards(
    day_number: int,
) -> tuple[
    list[tuple[Any, Any, str, LeaderboardConfig | None, list[leaderboard.RankedRow]]],
    list[int],
    list[int],
]:
    qualifying = [
        leaderboard.AttemptRow(
            attempt_id=a.pk,
            attempt_ref=a.ref,
            participant_id=a.participant_id,
            full_name=a.participant.full_name,
            unique_user_id=a.participant.unique_user_id or "",
            activity_id=a.activity_id,
            tier_id=a.tier_id,
            accuracy=a.accuracy,  # type: ignore[arg-type]
            time_taken_ms=a.time_taken_ms,  # type: ignore[arg-type]
            completed_at=a.completed_at,  # type: ignore[arg-type]
            state=a.state,
            reward_entry_id=a.reward_entry_id,
            first_completion_entry_id=a.first_completion_entry_id,
        )
        for a in Attempt.objects.select_related("participant")
        .filter(
            Q(mystery_config__isnull=True) | Q(verification_method="FILE_IMPORT"),
            festival_day=day_number,
            state__in=[AttemptState.APPROVED, AttemptState.REWARDED],
            accuracy__isnull=False,
            time_taken_ms__isnull=False,
            completed_at__isnull=False,
        )
        .order_by("id")
    ]
    boards = leaderboard._effective_configs_for_live(  # noqa: SLF001
        extra_tier_ids={r.tier_id for r in qualifying}
    )

    planned = []
    paying_pids: set[int] = set()
    config_ids: set[int] = set()
    for act, tr, sc, cfg, rewards_by_rank in boards:
        matching = [
            r
            for r in qualifying
            if r.activity_id == act.pk and (sc == BoardScope.COMBINED or r.tier_id == tr.pk)
        ]
        tie_breaker = cfg.tie_breaker if cfg else TieBreaker.EARLIER_COMPLETION
        tie_payout = cfg.tie_payout if cfg else TiePayout.SHARE
        prizes_enabled = cfg.prizes_enabled if cfg else False
        rewarded_ranks = cfg.rewarded_ranks if cfg else 0
        min_part = cfg.min_participation if cfg else 1
        ranked = leaderboard.allocate_rewards(
            leaderboard.rank_rows(matching, tie_breaker=tie_breaker),
            prizes_enabled=prizes_enabled,
            rewarded_ranks=rewarded_ranks,
            rewards_by_rank=rewards_by_rank,
            tie_payout=tie_payout,
            min_participation=min_part,
        )
        if cfg is not None:
            config_ids.add(cfg.pk)
        for item in ranked:
            if item.reward_coins > 0:
                paying_pids.add(item.row.participant_id)
        planned.append((act, tr, sc, cfg, ranked))
    return planned, sorted(paying_pids), sorted(config_ids)


def preview_settlement(*, day_number: int) -> dict[str, Any]:
    """Dry-run assessment of day settlement readiness and projected payouts."""
    if (
        day_number < 1
        or day_number > 2_000_000_000
        or not FestivalDay.objects.filter(day_number=day_number).exists()
    ):
        raise errors.not_found("There is no such festival day.")
    now = clock.instant()
    existing = DaySettlement.objects.filter(day_id=day_number).first()
    if existing is not None:
        grouped: dict[tuple[int, str, int | None], dict[str, Any]] = {}
        for st in (
            BoardStanding.objects.select_related("activity", "tier")
            .filter(settlement=existing)
            .order_by("activity_id", "scope", "tier_id", "rank", "id")
        ):
            key = (st.activity_id, st.scope, st.tier_id)
            bucket = grouped.setdefault(
                key,
                {
                    "activity_id": st.activity_id,
                    "activity_title": st.activity.title,
                    "scope": st.scope,
                    "tier_id": st.tier_id,
                    "tier_code": st.tier.code if st.tier else None,
                    "config_version": st.config_version,
                    "entry_count": 0,
                    "payout_count": 0,
                    "payout_coins": 0,
                },
            )
            bucket["entry_count"] += 1
            if st.reward_coins > 0:
                bucket["payout_count"] += 1
                bucket["payout_coins"] += st.reward_coins
        empty_blockers = BlockerAssessment((), (), (), (), (), ()).as_json()
        return {
            "day": day_number,
            "settled": True,
            "settlement_ref": existing.ref,
            "can_settle": False,
            "blockers": empty_blockers,
            "totals": {
                "standings": existing.standing_count,
                "payout_count": existing.payout_count,
                "payout_coins": existing.payout_coins,
            },
            "boards": list(grouped.values()),
        }
    assessment = assess_day_blockers(day_number, now=now)
    planned, _, _ = _plan_boards(day_number)
    boards_summary = []
    total_standings = 0
    total_payout_coins = 0
    total_payout_count = 0
    for act, tr, sc, cfg, ranked in planned:
        payouts = [item for item in ranked if item.reward_coins > 0]
        coins = sum(item.reward_coins for item in payouts)
        total_standings += len(ranked)
        total_payout_coins += coins
        total_payout_count += len(payouts)
        boards_summary.append(
            {
                "activity_id": act.pk,
                "activity_title": act.title,
                "scope": sc,
                "tier_id": tr.pk if tr else None,
                "tier_code": tr.code if tr else None,
                "config_version": cfg.version if cfg else 1,
                "entry_count": len(ranked),
                "payout_count": len(payouts),
                "payout_coins": coins,
            }
        )
    return {
        "day": day_number,
        "settled": existing is not None,
        "settlement_ref": existing.ref if existing else None,
        "can_settle": assessment.can_settle if existing is None else False,
        "blockers": assessment.as_json(),
        "totals": {
            "standings": total_standings,
            "payout_count": total_payout_count,
            "payout_coins": total_payout_coins,
        },
        "boards": boards_summary,
    }


def settle_day(
    *,
    actor_id: int | None,
    day_number: int,
    mode: str = SettlementMode.MANUAL,
    confirm_total: int | None = None,
    reason: str = "",
    wait_lock: bool = True,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> SettleOutcome:
    """Atomically settle `day_number`, write `DaySettlement` + `BoardStanding` and post
    `LEADERBOARD_REWARD` entries (FR-SQ-63..64c, LB-06). Replay returns `replayed=True`."""
    if (
        day_number < 1
        or day_number > 2_000_000_000
        or not FestivalDay.objects.filter(day_number=day_number).exists()
    ):
        raise errors.not_found("There is no such festival day.")
    if mode not in SettlementMode.values:
        raise ValueError(f"Unsupported settlement mode: {mode}")
    if mode == SettlementMode.MANUAL and actor_id is None:
        raise RuntimeError("Manual settlement requires an actor_id.")

    blocked_refusal: _BlockedError | None = None
    outcome: SettleOutcome | None = None

    with transaction.atomic():
        if not locks.day_lock(day_number, shared=False, wait=wait_lock):  # G0 exclusive day lock
            raise _BusyDaySkip
        if mode == SettlementMode.MANUAL:
            current_actor(actor_id, roles={Role.ADMIN, Role.SIDEQUEST_MANAGER})
        now = clock.instant()
        existing = DaySettlement.objects.filter(day_id=day_number).first()
        if existing is not None:
            return SettleOutcome(settlement=existing, replayed=True, excluded_incomplete=())

        assessment = assess_day_blockers(day_number, now=now)
        if not assessment.can_settle:
            api_err, code = _blocker_error(assessment)
            blocked_refusal = _BlockedError(api_err, code, assessment.as_json())
        else:
            planned, paying_pids, config_ids = _plan_boards(day_number)
            projected_coins = sum(
                item.reward_coins
                for _, _, _, _, ranked in planned
                for item in ranked
                if item.reward_coins > 0
            )
            if confirm_total is not None and confirm_total != projected_coins:
                raise errors.day_settlement_blocked(
                    "SETTLEMENT_PREVIEW_STALE",
                    "The projected payout total changed since your preview. Reload and try again.",
                    details={"expected_total": projected_coins, "confirm_total": confirm_total},
                )
            session = None
            actor_obj = None
            if mode == SettlementMode.MANUAL:
                if actor_id is None:
                    raise RuntimeError("Manual settlement requires an actor_id.")
                actor_ref = engine.Actor.staff(actor_id, roles={Role.ADMIN, Role.SIDEQUEST_MANAGER})
                if paying_pids:
                    session = engine.lock(participants=paying_pids, actor=actor_ref)  # G1 + G3
                    actor_obj = Account.objects.get(pk=actor_id)
                else:
                    actor_obj = lock_actor(actor_id, roles={Role.ADMIN, Role.SIDEQUEST_MANAGER})
            elif paying_pids:
                session = engine.lock(participants=paying_pids, actor=engine.Actor.system())

            locks.lock_leaderboard_configs(config_ids, locks.SHARE)  # G12 ascending

            total_standings = sum(len(ranked) for _, _, _, _, ranked in planned)
            payout_count = sum(
                1 for _, _, _, _, ranked in planned for item in ranked if item.reward_coins > 0
            )
            payout_coins = sum(
                item.reward_coins
                for _, _, _, _, ranked in planned
                for item in ranked
                if item.reward_coins > 0
            )
            snapshot = {
                "boards": [
                    {
                        "activity_id": act.pk,
                        "scope": sc,
                        "tier_id": tr.pk if tr else None,
                        "config_ref": cfg.ref if cfg else None,
                        "config_version": cfg.version if cfg else 1,
                        "prizes_enabled": cfg.prizes_enabled if cfg else False,
                        "tie_breaker": cfg.tie_breaker if cfg else TieBreaker.EARLIER_COMPLETION,
                        "tie_payout": cfg.tie_payout if cfg else TiePayout.SHARE,
                        "min_participation": cfg.min_participation if cfg else 1,
                    }
                    for act, tr, sc, cfg, _ in planned
                ],
                "excluded_incomplete": list(assessment.excluded_incomplete_refs),
            }
            settlement = DaySettlement.objects.create(
                ref=_new_settlement_ref(),
                day_id=day_number,
                settled_by=actor_obj if mode == SettlementMode.MANUAL else None,
                settled_mode=mode,
                settled_at=now,
                standing_count=total_standings,
                payout_count=payout_count,
                payout_coins=payout_coins,
                reason=reason,
                config_snapshot=snapshot,
            )

            standing_rows: list[BoardStanding] = []
            for act, tr, sc, cfg, ranked in planned:
                cfg_ver = cfg.version if cfg else 1
                tier_code = tr.code if tr else "Combined"
                for item in ranked:
                    entry = None
                    if item.reward_coins > 0:
                        if session is None:
                            raise RuntimeError("Leaderboard payout requires an active ledger lock session.")
                        source_id = f"d{day_number}-a{act.pk}-t{tr.pk if tr else 0}-r{item.rank}-v{cfg_ver}"
                        entry = session.credit(
                            participant=item.row.participant_id,
                            type=EntryType.LEADERBOARD_REWARD,
                            amount=item.reward_coins,
                            source=Source("leaderboard_rank", source_id),
                            correlation_id=correlation_id,
                            reason=(
                                f"SideQuest leaderboard day {day_number}: {act.title} "
                                f"({tier_code}), rank #{item.rank} (config v{cfg_ver})"
                            ),
                        )
                    standing_rows.append(
                        BoardStanding(
                            settlement=settlement,
                            day_id=day_number,
                            activity=act,
                            scope=sc,
                            tier=tr,
                            config=cfg,
                            config_version=cfg_ver,
                            rank=item.rank,
                            tied_count=item.tied_count,
                            attempt_id=item.row.attempt_id,
                            participant_id=item.row.participant_id,
                            accuracy=item.row.accuracy,
                            time_taken_ms=item.row.time_taken_ms,
                            completed_at=item.row.completed_at,
                            reward_coins=item.reward_coins,
                            reward_entry_id=entry.id if entry is not None else None,
                        )
                    )
            if standing_rows:
                BoardStanding.objects.bulk_create(standing_rows)

            audit.record(
                AuditAction.SIDEQUEST_DAY_SETTLED,
                actor=actor_obj if mode == SettlementMode.MANUAL else audit.SYSTEM,
                correlation_id=correlation_id,
                source_address=source_address,
                target=("sidequest_day_settlement", settlement.ref),
                reason=reason,
                metadata={
                    "day": day_number,
                    "mode": mode,
                    "settlement_ref": settlement.ref,
                    "standing_count": total_standings,
                    "payout_count": payout_count,
                    "payout_coins": payout_coins,
                    "excluded_incomplete_count": len(assessment.excluded_incomplete_refs),
                },
            )
            outcome = SettleOutcome(
                settlement=settlement,
                replayed=False,
                excluded_incomplete=assessment.excluded_incomplete_refs,
            )

    if blocked_refusal is not None:
        if mode == SettlementMode.MANUAL and actor_id is not None:
            actor_row = Account.objects.filter(pk=actor_id).first()
            audit.record(
                AuditAction.SIDEQUEST_DAY_SETTLEMENT_REFUSED,
                actor=actor_row or audit.SYSTEM,
                correlation_id=correlation_id,
                source_address=source_address,
                target=("sidequest_day", str(day_number)),
                reason=reason,
                metadata={
                    "day": day_number,
                    "mode": mode,
                    "code": blocked_refusal.code,
                    **blocked_refusal.details,
                },
            )
        raise blocked_refusal.api_error
    if outcome is None:
        raise RuntimeError("Settlement finished without outcome.")
    return outcome


def auto_settle_due_days(*, now: datetime | None = None) -> dict[str, int]:
    """Scheduled sweep: settle past festival days, or today once configured `settlement_local_time`
    has passed in IST. Skips blocked days cleanly."""
    now = now or clock.instant()
    start = PlatformSettings.objects.values_list("festival_start_date", flat=True).get(pk=1)
    if start is None:
        return {"settled": 0, "skipped": 0, "blocked": 0}
    local_now = now.astimezone(clock.IST)
    today_date = local_now.date()
    today_time = local_now.time()
    configured_times = [
        t
        for t in LeaderboardConfig.objects.filter(settlement_local_time__isnull=False).values_list(
            "settlement_local_time", flat=True
        )
    ]
    latest_close = max(configured_times) if configured_times else None

    settled_days = set(DaySettlement.objects.values_list("day_id", flat=True))
    counts = {"settled": 0, "skipped": 0, "blocked": 0}
    for day_number in FestivalDay.objects.order_by("day_number").values_list("day_number", flat=True):
        if day_number in settled_days:
            continue
        day_date = start + timedelta(days=day_number - 1)
        due = day_date < today_date or (
            day_date == today_date and latest_close is not None and today_time >= latest_close
        )
        if not due:
            counts["skipped"] += 1
            continue
        try:
            res = settle_day(
                actor_id=None,
                day_number=day_number,
                mode=SettlementMode.AUTO,
                wait_lock=False,
                reason="Scheduled end-of-day settlement",
                correlation_id=uuid.uuid4(),
            )
            if not res.replayed:
                counts["settled"] += 1
        except _BusyDaySkip:
            counts["skipped"] += 1
        except ApiError:
            counts["blocked"] += 1
    return counts


def leaderboard_day_references(day_numbers: Sequence[int]) -> dict[int, list[str]]:
    """`festival.days.register_day_reference_check` hook: prevent removing settled festival days."""
    refs_out: dict[int, list[str]] = {}
    for day_num, ref in DaySettlement.objects.filter(day_id__in=day_numbers).values_list("day_id", "ref"):
        refs_out.setdefault(day_num, []).append(f"SideQuest settlement {ref}")
    return refs_out
