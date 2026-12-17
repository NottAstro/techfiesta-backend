# ruff: noqa: S101, S106, E501
"""4.8d pure ranking/payout unit tests, Admin leaderboard config, permissions, and LB-C1 privacy."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival import service as festival_service
from apps.festival.models import LeaderboardNameDisplay, PlatformSettings
from apps.sidequest import leaderboard, settlement
from apps.sidequest.models import (
    BoardScope,
    DaySettlement,
    LeaderboardConfig,
    SettlementMode,
    TieBreaker,
    TiePayout,
)
from tests.sidequest.world import ADMIN, call, ist, person, signed_in

pytestmark = pytest.mark.django_db


def _row(
    pid: int,
    aid: int,
    *,
    acc: str = "95.00",
    ms: int = 10000,
    completed=None,
    name: str = "Asha Rao",
    activity_id: int = 1,
    tier_id: int = 1,
) -> leaderboard.AttemptRow:
    return leaderboard.AttemptRow(
        attempt_id=aid,
        attempt_ref=f"SA-UNIT{aid:04d}",
        participant_id=pid,
        full_name=name,
        unique_user_id=f"TF26-{pid:06d}",
        activity_id=activity_id,
        tier_id=tier_id,
        accuracy=Decimal(acc),
        time_taken_ms=ms,
        completed_at=completed or ist(1, 10, 0),
        state="APPROVED",
        reward_entry_id=None,
        first_completion_entry_id=None,
    )


@pytest.mark.srs("FR-SQ-62", "FR-SQ-62a", "FR-SQ-62b", "FR-SQ-63a", "FR-SQ-63b")
def test_pure_ranking_and_reward_allocation_rules():
    t0 = ist(1, 10, 0)
    # Two rows for participant 1: only best attempt (98% vs 92%) is kept (LB-01).
    # Participant 2 and 3 tie on accuracy=95.00 and time=12000; completed_at decides under EARLIER_COMPLETION (LB-15).
    rows = [
        _row(1, 10, acc="92.00", ms=9000, completed=t0),
        _row(1, 11, acc="98.00", ms=11000, completed=t0 + timedelta(minutes=5)),
        _row(2, 12, acc="95.00", ms=12000, completed=t0 + timedelta(minutes=2)),
        _row(3, 13, acc="95.00", ms=12000, completed=t0 + timedelta(minutes=1)),
    ]
    ordered = leaderboard.rank_rows(rows, tie_breaker=TieBreaker.EARLIER_COMPLETION)
    assert [(r.rank, r.tied_count, r.row.participant_id) for r in ordered] == [
        (1, 1, 1),
        (2, 1, 3),
        (3, 1, 2),
    ]

    # Shared competition ranking (1, 1, 3) + SHARE ceil(25/3) == 9 each (LB-02, FR-REG-16)
    tied = [
        _row(1, 1, acc="99.00", ms=5000, completed=t0),
        _row(2, 2, acc="99.00", ms=5000, completed=t0 + timedelta(seconds=5)),
        _row(3, 3, acc="99.00", ms=5000, completed=t0 + timedelta(seconds=9)),
        _row(4, 4, acc="90.00", ms=6000, completed=t0 + timedelta(seconds=10)),
    ]
    shared = leaderboard.rank_rows(tied, tie_breaker=TieBreaker.SHARED_RANK)
    assert [(r.rank, r.tied_count, r.row.participant_id) for r in shared] == [
        (1, 3, 1),
        (1, 3, 2),
        (1, 3, 3),
        (4, 1, 4),
    ]
    paid_share = leaderboard.allocate_rewards(
        shared,
        prizes_enabled=True,
        rewarded_ranks=3,
        rewards_by_rank={1: 25, 2: 15, 3: 10},
        tie_payout=TiePayout.SHARE,
        min_participation=3,
    )
    assert [(p.rank, p.reward_coins) for p in paid_share] == [(1, 9), (1, 9), (1, 9), (4, 0)]

    # DUPLICATE pays full pool to each tied entrant
    paid_dup = leaderboard.allocate_rewards(
        shared,
        prizes_enabled=True,
        rewarded_ranks=3,
        rewards_by_rank={1: 25, 2: 15, 3: 10},
        tie_payout=TiePayout.DUPLICATE,
        min_participation=3,
    )
    assert [(p.rank, p.reward_coins) for p in paid_dup] == [(1, 25), (1, 25), (1, 25), (4, 0)]

    # Minimum participation & prizes disabled both yield zero payouts (LB-04, FR-SQ-63b)
    below_min = leaderboard.allocate_rewards(
        shared,
        prizes_enabled=True,
        rewarded_ranks=3,
        rewards_by_rank={1: 25},
        tie_payout=TiePayout.SHARE,
        min_participation=5,
    )
    assert all(p.reward_coins == 0 for p in below_min)
    no_prizes = leaderboard.allocate_rewards(
        shared, prizes_enabled=False, rewarded_ranks=3, rewards_by_rank={1: 25}, min_participation=1
    )
    assert all(p.reward_coins == 0 for p in no_prizes)


@pytest.mark.srs("FR-SQ-61", "FR-CFG-13")
@pytest.mark.srs(
    "AT-RBAC-06", "AT-RBAC-07", scope="infrastructure"
)  # the reward configuration, not the coin routes
def test_admin_config_crud_audit_stale_version_day_settled_and_permissions(world):
    admin = signed_in(world.admin)
    sqm = signed_in(world.sqm)
    ec = signed_in(world.coordinator)
    p = signed_in(world.registered())
    cm = signed_in(person(Role.COIN_MANAGER))

    # SQM & Admin read config; participant/EC/CM refused
    assert call(sqm, "GET", f"{ADMIN}/leaderboards/config").status_code == 200
    assert call(p, "GET", f"{ADMIN}/leaderboards/config").status_code == 403
    assert call(ec, "GET", f"{ADMIN}/leaderboards/config").status_code == 403
    assert call(cm, "GET", f"{ADMIN}/leaderboards/config").status_code == 403

    # SQM & CM cannot configure leaderboard rewards (CONFIGURE_LEADERBOARD_REWARDS is Admin-only)
    body = {
        "activity_id": world.activity.pk,
        "scope": BoardScope.PER_TIER,
        "tier_id": world.tiers["EASY"].pk,
        "prizes_enabled": True,
        "rewards": [{"rank": 1, "coins": 30}, {"rank": 2, "coins": 20}, {"rank": 3, "coins": 10}],
        "tie_breaker": TieBreaker.EARLIER_COMPLETION,
        "tie_payout": TiePayout.SHARE,
        "min_participation": 3,
        "settlement_local_time": "20:00",
        "reason": "Day 1 prizes",
        "version": None,
    }
    assert call(sqm, "PUT", f"{ADMIN}/leaderboards/config/save", body).status_code == 403
    assert call(cm, "PUT", f"{ADMIN}/leaderboards/config/save", body).status_code == 403

    r = call(admin, "PUT", f"{ADMIN}/leaderboards/config/save", body)
    assert r.status_code == 200, r.content
    cfg = r.json()["config"]
    assert cfg["version"] == 1 and cfg["rewards"] == [
        {"rank": 1, "coins": 30},
        {"rank": 2, "coins": 20},
        {"rank": 3, "coins": 10},
    ]

    # Audit carries before/after + reason (FR-CFG-13)
    ev = AuditLog.objects.filter(action=AuditAction.SIDEQUEST_LEADERBOARD_CONFIGURED).latest("id")
    assert ev.reason == "Day 1 prizes" and ev.metadata["after"]["version"] == 1

    # Missing reason -> 400; stale version -> 409 STALE_VERSION
    no_reason = call(
        admin, "PUT", f"{ADMIN}/leaderboards/config/save", {**body, "reason": "  ", "version": 1}
    )
    assert no_reason.status_code == 400
    stale = call(admin, "PUT", f"{ADMIN}/leaderboards/config/save", {**body, "version": 99})
    assert stale.status_code == 409 and stale.json()["reason"] == "STALE_VERSION"

    # Settle Day 1 with 0 attempts -> config save referencing day=1 refuses DAY_SETTLED
    out = settlement.settle_day(
        actor_id=world.admin.pk,
        day_number=1,
        mode=SettlementMode.MANUAL,
        confirm_total=0,
        reason="Empty close",
        correlation_id=uuid.uuid4(),
    )
    assert DaySettlement.objects.filter(pk=out.settlement.pk).exists()
    blocked_cfg = call(admin, "PUT", f"{ADMIN}/leaderboards/config/save", {**body, "version": 1, "day": 1})
    assert blocked_cfg.status_code == 409 and blocked_cfg.json()["reason"] == "DAY_SETTLED"


@pytest.mark.srs("FR-SQ-61")
def test_name_display_setting_formats_and_redacts_on_leaderboard():
    assert leaderboard.format_participant_name("Asha Rao", LeaderboardNameDisplay.NONE) == "Participant"
    assert (
        leaderboard.format_participant_name("Asha Rao", LeaderboardNameDisplay.FIRST_NAME_INITIAL)
        == "Asha R."
    )
    assert leaderboard.format_participant_name("Cher", LeaderboardNameDisplay.FIRST_NAME_INITIAL) == "Cher"

    # PlatformSettings field validates enum strictly
    row = PlatformSettings.objects.get(pk=1)
    assert row.leaderboard_name_display == LeaderboardNameDisplay.NONE
    updated = festival_service.update_settings(
        actor=person(Role.ADMIN),
        expected_version=row.version,
        reason="LB-C1 test",
        changes={"leaderboard_name_display": LeaderboardNameDisplay.FIRST_NAME_INITIAL},
        correlation_id=uuid.uuid4(),
    )
    assert updated.leaderboard_name_display == LeaderboardNameDisplay.FIRST_NAME_INITIAL
    assert LeaderboardConfig.objects.count() == 0  # sanity: unrelated untouched
