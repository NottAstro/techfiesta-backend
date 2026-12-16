"""Daily SideQuest leaderboard ranking, configuration and derived amendments (slice 4.8d).

Pure ranking (`rank_rows`, `allocate_rewards`), Admin board configuration (`configure_board`) and read-only
leaderboard views (`boards_for_day`). Settled days read immutable `BoardStanding` rows and derive
post-settlement amendments (`DISQUALIFIED`, `REWARD_REVERSED`, `LATE_FLAG_APPROVED`) at read time without
mutating published history (FR-SQ-65, LB-17).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.accounts.models import Account, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events.scope import lock_actor
from apps.festival.models import FestivalDay, LeaderboardNameDisplay, PlatformSettings
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType

from . import configuration, errors, locks, refs
from .models import (
    Attempt,
    AttemptState,
    BoardScope,
    BoardStanding,
    DaySettlement,
    DifficultyTier,
    LeaderboardConfig,
    LeaderboardReward,
    ProctorFlag,
    QuestActivity,
    ResolutionKind,
    TieBreaker,
    TiePayout,
)


@dataclass(frozen=True)
class AttemptRow:
    attempt_id: int
    attempt_ref: str
    participant_id: int
    full_name: str
    unique_user_id: str
    activity_id: int
    tier_id: int
    accuracy: Decimal
    time_taken_ms: int
    completed_at: datetime
    state: str
    reward_entry_id: int | None
    first_completion_entry_id: int | None


@dataclass(frozen=True)
class RankedRow:
    rank: int
    tied_count: int
    row: AttemptRow
    reward_coins: int = 0


def format_participant_name(full_name: str, mode: str) -> str:
    """LB-C1: NONE hides participant names entirely; FIRST_NAME_INITIAL exposes only first name + initial."""
    if mode != LeaderboardNameDisplay.FIRST_NAME_INITIAL:
        return "Participant"
    parts = (full_name or "").strip().split()
    if len(parts) >= 2:
        return f"{parts[0]} {parts[-1][0].upper()}."
    if parts:
        return parts[0]
    return "Participant"


def _best_per_participant(rows: Sequence[AttemptRow]) -> list[AttemptRow]:
    """Keep each participant's single best qualifying attempt on a board (prevents duplicate participant
    spots and guarantees 1:1 `LEADERBOARD_REWARD:leaderboard_rank:<board>:<pid>` keys)."""
    best: dict[int, AttemptRow] = {}
    for r in rows:
        key = (-r.accuracy, r.time_taken_ms, r.completed_at, r.attempt_id)
        cur = best.get(r.participant_id)
        if cur is None or key < (-cur.accuracy, cur.time_taken_ms, cur.completed_at, cur.attempt_id):
            best[r.participant_id] = r
    return list(best.values())


def rank_rows(
    rows: Sequence[AttemptRow], *, tie_breaker: str = TieBreaker.EARLIER_COMPLETION
) -> list[RankedRow]:
    """Pure ranking (FR-SQ-62 / FR-SQ-62a / LB-15): accuracy DESC, time ASC, completed_at ASC."""
    unique_rows = _best_per_participant(rows)
    if not unique_rows:
        return []
    ordered = sorted(
        unique_rows,
        key=lambda r: (-r.accuracy, r.time_taken_ms, r.completed_at, r.attempt_id),
    )
    if tie_breaker == TieBreaker.EARLIER_COMPLETION:
        return [RankedRow(rank=idx + 1, tied_count=1, row=r) for idx, r in enumerate(ordered)]

    ranked: list[RankedRow] = []
    idx = 0
    n = len(ordered)
    while idx < n:
        key = (ordered[idx].accuracy, ordered[idx].time_taken_ms)
        end = idx + 1
        while end < n and (ordered[end].accuracy, ordered[end].time_taken_ms) == key:
            end += 1
        group_size = end - idx
        rank_num = idx + 1
        for pos in range(idx, end):
            ranked.append(RankedRow(rank=rank_num, tied_count=group_size, row=ordered[pos]))
        idx = end
    return ranked


def allocate_rewards(
    ranked: Sequence[RankedRow],
    *,
    prizes_enabled: bool,
    rewarded_ranks: int,
    rewards_by_rank: dict[int, int],
    tie_payout: str = TiePayout.SHARE,
    min_participation: int = 1,
) -> list[RankedRow]:
    """Attach `reward_coins` per FR-SQ-63a/b: SHARE splits rounded up (FR-REG-16), DUPLICATE pays full."""
    if not ranked:
        return []
    if not prizes_enabled or rewarded_ranks <= 0 or len(ranked) < min_participation:
        return [RankedRow(rank=r.rank, tied_count=r.tied_count, row=r.row, reward_coins=0) for r in ranked]

    out: list[RankedRow] = []
    idx = 0
    n = len(ranked)
    while idx < n:
        r_num = ranked[idx].rank
        end = idx + 1
        while end < n and ranked[end].rank == r_num:
            end += 1
        group_size = end - idx
        pool = rewards_by_rank.get(r_num, 0) if r_num <= rewarded_ranks else 0
        if pool <= 0:
            each = 0
        elif tie_payout == TiePayout.DUPLICATE or group_size == 1:
            each = pool
        else:
            each = (pool + group_size - 1) // group_size
        for pos in range(idx, end):
            item = ranked[pos]
            out.append(RankedRow(rank=item.rank, tied_count=item.tied_count, row=item.row, reward_coins=each))
        idx = end
    return out


def _config_payload(cfg: LeaderboardConfig, rewards: Sequence[LeaderboardReward]) -> dict[str, Any]:
    return {
        "id": cfg.pk,
        "ref": cfg.ref,
        "scope": cfg.scope,
        "activity_id": cfg.activity_id,
        "activity_title": cfg.activity.title,
        "tier_id": cfg.tier_id,
        "tier_code": cfg.tier.code if cfg.tier else None,
        "tier_label": cfg.tier.label if cfg.tier else None,
        "prizes_enabled": cfg.prizes_enabled,
        "rewarded_ranks": cfg.rewarded_ranks,
        "rewards": [{"rank": r.rank, "coins": r.coins} for r in sorted(rewards, key=lambda x: x.rank)],
        "tie_breaker": cfg.tie_breaker,
        "tie_payout": cfg.tie_payout,
        "min_participation": cfg.min_participation,
        "settlement_local_time": cfg.settlement_local_time.strftime("%H:%M")
        if cfg.settlement_local_time is not None
        else None,
        "version": cfg.version,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
    }


def list_configs() -> dict[str, Any]:
    """Return configured boards and active tiers that currently use default (no-prize) rules."""
    configs = list(
        LeaderboardConfig.objects.select_related("activity", "tier")
        .prefetch_related("rewards")
        .order_by("activity_id", "scope", "tier_id", "id")
    )
    configured_pairs = {(c.activity_id, c.tier_id) for c in configs if c.scope == BoardScope.PER_TIER}
    items = [_config_payload(c, list(c.rewards.all())) for c in configs]
    unconfigured_tiers = []
    for tier in (
        DifficultyTier.objects.select_related("activity")
        .filter(active=True, activity__active=True)
        .order_by("activity_id", "sort", "id")
    ):
        if (tier.activity_id, tier.id) not in configured_pairs:
            unconfigured_tiers.append(
                {
                    "activity_id": tier.activity_id,
                    "activity_title": tier.activity.title,
                    "tier_id": tier.id,
                    "tier_code": tier.code,
                    "tier_label": tier.label,
                }
            )
    return {"configs": items, "unconfigured_tiers": unconfigured_tiers}


def _new_lb_ref() -> str:
    for _ in range(10):
        candidate = refs.new_ref(refs.LEADERBOARD)
        if not LeaderboardConfig.objects.filter(ref=candidate).exists():
            return candidate
    raise RuntimeError("Could not allocate unique LB reference.")


def _parse_reward_table(
    *, prizes_enabled: bool, raw_table: list[dict[str, Any]]
) -> tuple[int, list[tuple[int, int]]]:
    if not prizes_enabled:
        return 0, []
    if not isinstance(raw_table, list) or not raw_table:
        raise errors.invalid("rewards", "Provide at least one rank reward when prizes are enabled.")
    if len(raw_table) > 20:
        raise errors.invalid("rewards", "At most 20 rewarded ranks are supported.")
    seen: dict[int, int] = {}
    for idx, entry in enumerate(raw_table):
        if not isinstance(entry, dict):
            raise errors.invalid("rewards", f"Reward row {idx + 1} must be an object.")
        rank = entry.get("rank")
        coins = entry.get("coins")
        if type(rank) is not int or rank < 1 or rank > len(raw_table):
            raise errors.invalid("rewards", "Ranks must be whole numbers 1..N without gaps.")
        if type(coins) is not int or coins < 1 or coins > 1_000_000:
            raise errors.invalid("rewards", "Coins per rank must be an integer between 1 and 1,000,000.")
        if rank in seen:
            raise errors.invalid("rewards", f"Duplicate rank {rank}.")
        seen[rank] = coins
    ordered = [(r, seen[r]) for r in range(1, len(raw_table) + 1)]
    return len(ordered), ordered


def configure_board(
    *,
    actor_id: int,
    activity_id: int,
    scope: str,
    tier_id: int | None,
    prizes_enabled: bool,
    reward_table: list[dict[str, Any]],
    tie_breaker: str,
    tie_payout: str,
    min_participation: int,
    settlement_local_time: time | None,
    reason: str,
    version: int | None = None,
    day_number: int | None = None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> dict[str, Any]:
    """Create or update one `LeaderboardConfig` (`CONFIGURE_LEADERBOARD_REWARDS`, Admin only)."""
    if scope not in BoardScope.values:
        raise errors.invalid("scope", "Scope must be PER_TIER or COMBINED.")
    if scope == BoardScope.PER_TIER and tier_id is None:
        raise errors.invalid("tier_id", "A tier is required for a PER_TIER board.")
    if scope == BoardScope.COMBINED and tier_id is not None:
        raise errors.invalid("tier_id", "A COMBINED board cannot specify a tier.")
    if tie_breaker not in TieBreaker.values:
        raise errors.invalid("tie_breaker", "Invalid tie-breaking method.")
    if tie_payout not in TiePayout.values:
        raise errors.invalid("tie_payout", "Invalid tie payout rule.")
    if type(min_participation) is not int or min_participation < 1 or min_participation > 1000:
        raise errors.invalid("min_participation", "Minimum participation must be between 1 and 1000.")
    rewarded_ranks, parsed_rewards = _parse_reward_table(
        prizes_enabled=prizes_enabled, raw_table=reward_table
    )

    if day_number is not None and not FestivalDay.objects.filter(day_number=day_number).exists():
        raise errors.not_found("There is no such festival day.")

    with transaction.atomic():
        if day_number is not None:
            locks.day_lock(day_number, shared=True)  # G0 shared day lock before account locks (IC-4 / LB-06)
            if DaySettlement.objects.filter(day_id=day_number).exists():
                raise errors.day_settled()
        else:
            for d_num in FestivalDay.objects.order_by("day_number").values_list("day_number", flat=True):
                locks.day_lock(d_num, shared=True)  # G0 shared serialisation with concurrent settle_day (R-5)
        me = lock_actor(actor_id, roles={Role.ADMIN})
        locks.lock_counter(locks.UPDATE)
        activity = QuestActivity.objects.filter(pk=activity_id).first()
        if activity is None:
            raise errors.invalid("activity_id", "There is no such SideQuest activity.")
        tier = None
        if tier_id is not None:
            tier = DifficultyTier.objects.filter(pk=tier_id, activity_id=activity.pk).first()
            if tier is None:
                raise errors.invalid("tier_id", "This tier does not belong to the chosen activity.")

        qs = LeaderboardConfig.objects.select_for_update().filter(
            activity_id=activity.pk, scope=scope, tier_id=tier.pk if tier else None
        )
        existing = qs.first()
        if existing is None:
            if version is not None:
                raise errors.stale_leaderboard_config()
            before: dict[str, Any] = {}
            try:
                with transaction.atomic():
                    cfg = LeaderboardConfig.objects.create(
                        ref=_new_lb_ref(),
                        scope=scope,
                        activity=activity,
                        tier=tier,
                        prizes_enabled=prizes_enabled,
                        rewarded_ranks=rewarded_ranks,
                        tie_breaker=tie_breaker,
                        tie_payout=tie_payout,
                        min_participation=min_participation,
                        settlement_local_time=settlement_local_time,
                        version=1,
                        updated_by=me,
                    )
            except IntegrityError as exc:
                raise errors.conflict(
                    "activity_id", "A configuration for this board already exists."
                ) from exc
        else:
            if version is None or existing.version != version:
                raise errors.stale_leaderboard_config()
            before_rewards = list(
                LeaderboardReward.objects.filter(config=existing).order_by("rank").values("rank", "coins")
            )
            before = {
                "prizes_enabled": existing.prizes_enabled,
                "rewarded_ranks": existing.rewarded_ranks,
                "tie_breaker": existing.tie_breaker,
                "tie_payout": existing.tie_payout,
                "min_participation": existing.min_participation,
                "settlement_local_time": existing.settlement_local_time.strftime("%H:%M")
                if existing.settlement_local_time
                else None,
                "rewards": before_rewards,
                "version": existing.version,
            }
            existing.prizes_enabled = prizes_enabled
            existing.rewarded_ranks = rewarded_ranks
            existing.tie_breaker = tie_breaker
            existing.tie_payout = tie_payout
            existing.min_participation = min_participation
            existing.settlement_local_time = settlement_local_time
            existing.version += 1
            existing.updated_by = me
            existing.save()
            LeaderboardReward.objects.filter(config=existing).delete()
            cfg = existing

        reward_objs = [LeaderboardReward(config=cfg, rank=r, coins=c) for r, c in parsed_rewards]
        if reward_objs:
            LeaderboardReward.objects.bulk_create(reward_objs)
        cfg.refresh_from_db()
        payload = _config_payload(cfg, reward_objs)
        configuration._bump(me, "LEADERBOARD", payload)  # noqa: SLF001
        audit.record(
            AuditAction.SIDEQUEST_LEADERBOARD_CONFIGURED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            target=("sidequest_leaderboard", cfg.ref),
            reason=reason,
            metadata={
                "board_ref": cfg.ref,
                "scope": scope,
                "activity_id": activity.pk,
                "tier_id": tier.pk if tier else None,
                "before": before,
                "after": {
                    "prizes_enabled": cfg.prizes_enabled,
                    "rewarded_ranks": cfg.rewarded_ranks,
                    "tie_breaker": cfg.tie_breaker,
                    "tie_payout": cfg.tie_payout,
                    "min_participation": cfg.min_participation,
                    "settlement_local_time": payload["settlement_local_time"],
                    "rewards": payload["rewards"],
                    "version": cfg.version,
                },
            },
        )
        return payload


def _derive_amendments(
    standings: Sequence[BoardStanding], *, settled_at: datetime
) -> dict[int, list[dict[str, Any]]]:
    """LB-17 / FR-SQ-65: compute post-settlement amendments without touching `BoardStanding`."""
    if not standings:
        return {}
    entry_ids: set[int] = set()
    attempt_ids: set[int] = set()
    for st in standings:
        attempt_ids.add(st.attempt_id)
        if st.reward_entry_id:
            entry_ids.add(st.reward_entry_id)
        if st.attempt.reward_entry_id:
            entry_ids.add(st.attempt.reward_entry_id)
        if st.attempt.first_completion_entry_id:
            entry_ids.add(st.attempt.first_completion_entry_id)

    reversals_by_target: dict[int, list[LedgerEntry]] = defaultdict(list)
    rev_req_refs: dict[int, str] = {}
    if entry_ids:
        rev_rows = list(
            LedgerEntry.objects.filter(
                linked_entry_id__in=entry_ids,
                type__in=[EntryType.REVERSAL, EntryType.TOPUP_REVERSAL],
                created_at__gte=settled_at,
            ).order_by("id")
        )
        for rev in rev_rows:
            if rev.linked_entry_id is not None:
                reversals_by_target[rev.linked_entry_id].append(rev)
        if rev_rows:
            rev_req_refs = dict(
                ReversalRequest.objects.filter(applied_entry_id__in=[r.pk for r in rev_rows]).values_list(
                    "applied_entry_id", "ref"
                )
            )

    flags_by_attempt: dict[int, list[ProctorFlag]] = defaultdict(list)
    if attempt_ids:
        for fl in (
            ProctorFlag.objects.select_related("resolution")
            .filter(attempt_id__in=attempt_ids)
            .order_by("created_at", "id")
        ):
            flags_by_attempt[fl.attempt_id].append(fl)

    amendments_by_attempt: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for st in standings:
        items: list[dict[str, Any]] = []
        att = st.attempt
        if att.state == AttemptState.DISQUALIFIED:
            items.append(
                {
                    "kind": "DISQUALIFIED_AFTER_SETTLEMENT",
                    "attempt_ref": att.ref,
                    "recorded_at": att.reviewed_at.isoformat() if att.reviewed_at else None,
                }
            )
        targets = [x for x in (st.reward_entry_id, att.reward_entry_id, att.first_completion_entry_id) if x]
        seen_rev_ids: set[int] = set()
        for t_id in targets:
            for rev in reversals_by_target.get(t_id, ()):
                if rev.pk in seen_rev_ids:
                    continue
                seen_rev_ids.add(rev.pk)
                items.append(
                    {
                        "kind": "REWARD_REVERSED",
                        "attempt_ref": att.ref,
                        "entry_ref": rev.ref,
                        "reversal_request_ref": rev_req_refs.get(rev.pk),
                        "recorded_at": rev.created_at.isoformat(),
                    }
                )
        for fl in flags_by_attempt.get(att.pk, ()):
            res = getattr(fl, "resolution", None)
            if res is not None and res.kind in (ResolutionKind.DISMISSED, ResolutionKind.REVIEWED):
                if (fl.created_at and fl.created_at > settled_at) or res.resolved_at > settled_at:
                    if att.state in (AttemptState.APPROVED, AttemptState.REWARDED):
                        items.append(
                            {
                                "kind": "LATE_FLAG_APPROVED",
                                "attempt_ref": att.ref,
                                "flag_ref": fl.ref,
                                "recorded_at": res.resolved_at.isoformat(),
                            }
                        )
        if items:
            amendments_by_attempt[st.attempt_id] = items
    return amendments_by_attempt


def _effective_configs_for_live(
    *, extra_tier_ids: Collection[int] = ()
) -> list[tuple[QuestActivity, DifficultyTier | None, str, LeaderboardConfig | None, dict[int, int]]]:
    """Return every board tuple `(activity, tier, scope, cfg, rewards_by_rank)` for a live day."""
    configs = list(
        LeaderboardConfig.objects.select_related("activity", "tier")
        .prefetch_related("rewards")
        .order_by("activity_id", "scope", "tier_id", "id")
    )
    cfg_by_key: dict[tuple[int, str, int | None], LeaderboardConfig] = {}
    rewards_by_cfg: dict[int, dict[int, int]] = {}
    for c in configs:
        cfg_by_key[(c.activity_id, c.scope, c.tier_id)] = c
        rewards_by_cfg[c.pk] = {r.rank: r.coins for r in c.rewards.all()}

    boards = []
    seen_keys: set[tuple[int, str, int | None]] = set()
    tier_filter = Q(active=True, activity__active=True)
    if extra_tier_ids:
        tier_filter = tier_filter | Q(pk__in=set(extra_tier_ids))
    for tier in (
        DifficultyTier.objects.select_related("activity")
        .filter(tier_filter)
        .order_by("activity_id", "sort", "id")
    ):
        key = (tier.activity_id, BoardScope.PER_TIER.value, tier.id)
        seen_keys.add(key)
        cfg = cfg_by_key.get(key)
        boards.append(
            (
                tier.activity,
                tier,
                BoardScope.PER_TIER.value,
                cfg,
                rewards_by_cfg.get(cfg.pk, {}) if cfg else {},
            )
        )
    for c in configs:
        key = (c.activity_id, c.scope, c.tier_id)
        if key not in seen_keys:
            seen_keys.add(key)
            boards.append((c.activity, c.tier, c.scope, c, rewards_by_cfg.get(c.pk, {})))
    return boards


def boards_for_day(
    *,
    day_number: int,
    activity_id: int | None = None,
    tier_id: int | None = None,
    viewer: Account,
    staff_mode: bool,
) -> dict[str, Any]:
    """FR-SQ-59..66: read settled or live isolated leaderboards for `day_number`."""
    if (
        day_number < 1
        or day_number > 2_000_000_000
        or not FestivalDay.objects.filter(day_number=day_number).exists()
    ):
        raise errors.not_found("There is no such festival day.")
    display_mode = PlatformSettings.objects.values_list("leaderboard_name_display", flat=True).get(pk=1)
    settlement = DaySettlement.objects.select_related("settled_by").filter(day_id=day_number).first()

    if settlement is not None:
        qs = (
            BoardStanding.objects.select_related(
                "activity", "tier", "config", "attempt", "participant", "reward_entry"
            )
            .filter(settlement=settlement)
            .order_by("activity_id", "scope", "tier_id", "rank", "id")
        )
        if activity_id is not None:
            qs = qs.filter(activity_id=activity_id)
        if tier_id is not None:
            qs = qs.filter(tier_id=tier_id)
        standings = list(qs)
        amendments_map = _derive_amendments(standings, settled_at=settlement.settled_at)
        standing_att_ids = {s.attempt_id for s in standings}
        late_results: list[dict[str, Any]] = []
        if staff_mode:
            late_qs = (
                Attempt.objects.select_related("activity", "tier")
                .filter(festival_day=day_number, submitted_at__gte=settlement.settled_at)
                .exclude(pk__in=standing_att_ids)
                .order_by("submitted_at", "id")
            )
            if activity_id is not None:
                late_qs = late_qs.filter(activity_id=activity_id)
            if tier_id is not None:
                late_qs = late_qs.filter(tier_id=tier_id)
            for la in late_qs[:100]:
                late_results.append(
                    {
                        "kind": "LATE_RESULT",
                        "attempt_ref": la.ref,
                        "activity_id": la.activity_id,
                        "tier_id": la.tier_id,
                        "state": la.state,
                        "recorded_at": la.submitted_at.isoformat() if la.submitted_at else None,
                    }
                )

        grouped: dict[tuple[int, str, int | None], list[BoardStanding]] = defaultdict(list)
        board_meta: dict[
            tuple[int, str, int | None], tuple[QuestActivity, str, DifficultyTier | None, int]
        ] = {}
        for st in standings:
            key = (st.activity_id, st.scope, st.tier_id)
            grouped[key].append(st)
            board_meta[key] = (st.activity, st.scope, st.tier, st.config_version)

        # Include configured boards with 0 standings too (respecting filters) so empty boards remain visible.
        if activity_id is None and tier_id is None:
            for act, tr, sc, cfg, _ in _effective_configs_for_live():
                key = (act.pk, sc, tr.pk if tr else None)
                if key not in board_meta:
                    board_meta[key] = (act, sc, tr, cfg.version if cfg else 1)

        boards = []
        for key in sorted(board_meta, key=lambda k: (k[0], k[1], k[2] or 0)):
            act, sc, tr, c_ver = board_meta[key]
            entries_out = []
            board_amendments = []
            for st in grouped.get(key, []):
                row_amendments = amendments_map.get(st.attempt_id, [])
                board_amendments.extend(row_amendments)
                entry_dict: dict[str, Any] = {
                    "rank": st.rank,
                    "tied_count": st.tied_count,
                    "attempt_ref": st.attempt.ref,
                    "display_name": format_participant_name(st.participant.full_name, display_mode),
                    "accuracy": str(st.accuracy),
                    "time_taken_ms": st.time_taken_ms,
                    "completed_at": st.completed_at.isoformat(),
                    "reward_coins": st.reward_coins,
                    "amended": bool(row_amendments),
                    "amendments": row_amendments,
                    "is_you": st.participant_id == viewer.pk,
                }
                if staff_mode:
                    entry_dict["participant_ref"] = st.participant.unique_user_id
                    if viewer.role in {Role.ADMIN, Role.SIDEQUEST_MANAGER}:
                        entry_dict["participant_name"] = st.participant.full_name
                    entry_dict["reward_entry_ref"] = st.reward_entry.ref if st.reward_entry else None
                entries_out.append(entry_dict)
            boards.append(
                {
                    "activity_id": act.pk,
                    "activity_title": act.title,
                    "scope": sc,
                    "tier_id": tr.pk if tr else None,
                    "tier_code": tr.code if tr else None,
                    "tier_label": tr.label if tr else None,
                    "config_version": c_ver,
                    "entry_count": len(entries_out),
                    "entries": entries_out,
                    "amendments": board_amendments,
                }
            )
        return {
            "day": day_number,
            "name_display": display_mode,
            "settled": True,
            "settlement": {
                "ref": settlement.ref,
                "mode": settlement.settled_mode,
                "settled_at": settlement.settled_at.isoformat(),
                "standing_count": settlement.standing_count,
                "payout_count": settlement.payout_count,
                "payout_coins": settlement.payout_coins,
            },
            "boards": boards,
            **({"late_results": late_results} if staff_mode else {}),
        }

    # LIVE (unsettled) day: query APPROVED/REWARDED attempts on this day only (FR-SQ-60, FR-SQ-61).
    qual_states = [AttemptState.APPROVED, AttemptState.REWARDED]
    query_states = [*qual_states, AttemptState.SUBMITTED] if staff_mode else qual_states
    att_qs = Attempt.objects.select_related("participant").filter(
        Q(mystery_config__isnull=True) | Q(verification_method="FILE_IMPORT"),
        festival_day=day_number,
        state__in=query_states,
        accuracy__isnull=False,
        time_taken_ms__isnull=False,
        completed_at__isnull=False,
    )
    if activity_id is not None:
        att_qs = att_qs.filter(activity_id=activity_id)
    if tier_id is not None:
        att_qs = att_qs.filter(tier_id=tier_id)

    all_rows = [
        AttemptRow(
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
        for a in att_qs.order_by("id")
    ]
    attempt_rows = [r for r in all_rows if r.state in qual_states]

    boards = []
    for act, tr, sc, cfg, rewards_by_rank in _effective_configs_for_live(
        extra_tier_ids={r.tier_id for r in attempt_rows}
    ):
        if activity_id is not None and act.pk != activity_id:
            continue
        if tier_id is not None and (tr is None or tr.pk != tier_id):
            continue
        matching = [
            r
            for r in attempt_rows
            if r.activity_id == act.pk and (sc == BoardScope.COMBINED or r.tier_id == tr.pk)
        ]
        tie_breaker = cfg.tie_breaker if cfg else TieBreaker.EARLIER_COMPLETION
        tie_payout = cfg.tie_payout if cfg else TiePayout.SHARE
        prizes_enabled = cfg.prizes_enabled if cfg else False
        rewarded_ranks = cfg.rewarded_ranks if cfg else 0
        min_part = cfg.min_participation if cfg else 1
        ranked = allocate_rewards(
            rank_rows(matching, tie_breaker=tie_breaker),
            prizes_enabled=prizes_enabled,
            rewarded_ranks=rewarded_ranks,
            rewards_by_rank=rewards_by_rank,
            tie_payout=tie_payout,
            min_participation=min_part,
        )
        entries_out = []
        for item in ranked:
            entry_dict = {
                "rank": item.rank,
                "tied_count": item.tied_count,
                "attempt_ref": item.row.attempt_ref,
                "display_name": format_participant_name(item.row.full_name, display_mode),
                "accuracy": str(item.row.accuracy),
                "time_taken_ms": item.row.time_taken_ms,
                "completed_at": item.row.completed_at.isoformat(),
                "reward_coins": item.reward_coins,
                "amended": False,
                "amendments": [],
                "is_you": item.row.participant_id == viewer.pk,
            }
            if staff_mode:
                entry_dict["participant_ref"] = item.row.unique_user_id
                if viewer.role in {Role.ADMIN, Role.SIDEQUEST_MANAGER}:
                    entry_dict["participant_name"] = item.row.full_name
                entry_dict["reward_entry_ref"] = None
            entries_out.append(entry_dict)
        board_payload: dict[str, Any] = {
            "activity_id": act.pk,
            "activity_title": act.title,
            "scope": sc,
            "tier_id": tr.pk if tr else None,
            "tier_code": tr.code if tr else None,
            "tier_label": tr.label if tr else None,
            "config_version": cfg.version if cfg else 1,
            "entry_count": len(entries_out),
            "entries": entries_out,
            "amendments": [],
        }
        if staff_mode:
            prov_matching = [
                r
                for r in all_rows
                if r.activity_id == act.pk and (sc == BoardScope.COMBINED or r.tier_id == tr.pk)
            ]
            prov_ranked = allocate_rewards(
                rank_rows(prov_matching, tie_breaker=tie_breaker),
                prizes_enabled=prizes_enabled,
                rewarded_ranks=rewarded_ranks,
                rewards_by_rank=rewards_by_rank,
                tie_payout=tie_payout,
                min_participation=min_part,
            )
            prov_out = []
            for item in prov_ranked:
                prov_row: dict[str, Any] = {
                    "rank": item.rank,
                    "tied_count": item.tied_count,
                    "attempt_ref": item.row.attempt_ref,
                    "display_name": format_participant_name(item.row.full_name, display_mode),
                    "accuracy": str(item.row.accuracy),
                    "time_taken_ms": item.row.time_taken_ms,
                    "completed_at": item.row.completed_at.isoformat(),
                    "reward_coins": item.reward_coins,
                    "state": item.row.state,
                    "provisional": item.row.state == AttemptState.SUBMITTED,
                    "participant_ref": item.row.unique_user_id,
                }
                if viewer.role in {Role.ADMIN, Role.SIDEQUEST_MANAGER}:
                    prov_row["participant_name"] = item.row.full_name
                prov_out.append(prov_row)
            board_payload["provisional_entries"] = prov_out
        boards.append(board_payload)
    return {
        "day": day_number,
        "name_display": display_mode,
        "settled": False,
        "settlement": None,
        "boards": boards,
    }


def amendments_for_day(*, day_number: int) -> dict[str, Any]:
    """Read-only post-settlement amendment summary for staff (FR-SQ-65, LB-17)."""
    if (
        day_number < 1
        or day_number > 2_000_000_000
        or not FestivalDay.objects.filter(day_number=day_number).exists()
    ):
        raise errors.not_found("There is no such festival day.")
    settlement = DaySettlement.objects.filter(day_id=day_number).first()
    if settlement is None:
        return {"day": day_number, "settled": False, "settlement_ref": None, "amendments": []}
    standings = list(
        BoardStanding.objects.select_related("activity", "tier", "attempt")
        .filter(settlement=settlement)
        .order_by("activity_id", "scope", "tier_id", "rank", "id")
    )
    amendments_map = _derive_amendments(standings, settled_at=settlement.settled_at)
    items: list[dict[str, Any]] = []
    standing_att_ids = {s.attempt_id for s in standings}
    for st in standings:
        for ev in amendments_map.get(st.attempt_id, ()):
            items.append(
                {
                    **ev,
                    "activity_id": st.activity_id,
                    "activity_title": st.activity.title,
                    "scope": st.scope,
                    "tier_code": st.tier.code if st.tier else None,
                    "rank": st.rank,
                }
            )
    late_qs = (
        Attempt.objects.select_related("activity", "tier")
        .filter(festival_day=day_number, submitted_at__gte=settlement.settled_at)
        .exclude(pk__in=standing_att_ids)
        .order_by("submitted_at", "id")[:100]
    )
    for la in late_qs:
        items.append(
            {
                "kind": "LATE_RESULT",
                "attempt_ref": la.ref,
                "activity_id": la.activity_id,
                "activity_title": la.activity.title,
                "scope": BoardScope.PER_TIER.value,
                "tier_code": la.tier.code if la.tier else None,
                "rank": None,
                "recorded_at": la.submitted_at.isoformat() if la.submitted_at else None,
            }
        )
    return {
        "day": day_number,
        "settled": True,
        "settlement_ref": settlement.ref,
        "amendments": items,
    }
