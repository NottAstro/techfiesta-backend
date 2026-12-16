"""SideQuest leaderboard and day settlement HTTP views (slice 4.8d; SRS §7.11 FR-SQ-59..66)."""

from __future__ import annotations

import datetime as dt

from rest_framework import status as http
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access import selectors as access_selectors
from apps.access.capabilities import Capability
from apps.access.models import GrantablePermission
from apps.access.permissions import requires
from apps.accounts.models import Role
from apps.audit import service as audit
from apps.audit.service import client_address
from apps.core.responses import ok
from apps.festival.models import FestivalDay, PlatformSettings

from . import clock, errors, leaderboard, settlement
from . import validation as v
from .models import SettlementMode

CanViewParticipantBoard = requires(
    Capability.VIEW_SIDEQUEST_LEADERBOARD, "Only a participant may open the public leaderboard."
)
CanViewStaffBoards = requires(
    Capability.VIEW_SIDEQUEST_BOARDS, "Only authorised SideQuest staff may view staff leaderboards."
)
CanConfigureRewards = requires(
    Capability.CONFIGURE_LEADERBOARD_REWARDS, "Only an Admin may configure leaderboard prizes."
)
CanSettleDay = requires(
    Capability.SETTLE_SIDEQUEST_DAY, "Only an Admin or SideQuest Manager may settle SideQuest days."
)

CONFIG_KEYS = frozenset(
    {
        "activity_id",
        "scope",
        "tier_id",
        "prizes_enabled",
        "rewards",
        "tie_breaker",
        "tie_payout",
        "min_participation",
        "settlement_local_time",
        "reason",
        "version",
        "day",
    }
)
SETTLE_KEYS = frozenset({"confirm_total", "reason"})


def _parse_optional_pos_int(raw: str | None, field: str) -> int | None:
    if raw is None or raw == "":
        return None
    if not (raw.isascii() and raw.isdigit()):
        raise errors.invalid(field, f"{field} must be a positive integer.")
    value = int(raw)
    if value < 1 or value > 2_000_000_000:
        raise errors.invalid(field, f"{field} is out of range.")
    return value


def _resolve_day_param(raw: str | None) -> int:
    parsed = _parse_optional_pos_int(raw, "day")
    if parsed is not None:
        return parsed
    start = PlatformSettings.objects.values_list("festival_start_date", flat=True).get(pk=1)
    if start is not None:
        today = clock.instant().astimezone(clock.IST).date()
        diff = (today - start).days + 1
        if diff >= 1 and FestivalDay.objects.filter(day_number=diff).exists():
            return diff
    first_day = FestivalDay.objects.order_by("day_number").values_list("day_number", flat=True).first()
    if first_day is None:
        raise errors.not_found("There is no such festival day.")
    return first_day


def _parse_local_time(raw: object) -> dt.time | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise errors.invalid("settlement_local_time", "Send settlement_local_time as HH:MM.")
    text = raw.strip()
    parts = text.split(":")
    if len(parts) not in (2, 3) or not all(p.isascii() and p.isdigit() for p in parts):
        raise errors.invalid("settlement_local_time", "Send settlement_local_time as HH:MM.")
    hour = int(parts[0])
    minute = int(parts[1])
    second = int(parts[2]) if len(parts) == 3 else 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise errors.invalid("settlement_local_time", "Invalid clock time.")
    return dt.time(hour=hour, minute=minute, second=second)


def _check_ec_board_scope(user) -> None:
    if user.role != Role.EVENT_COORDINATOR:
        return
    if access_selectors.has_permission(
        user, GrantablePermission.SIDEQUEST_MANAGE, context=access_selectors.NO_CONTEXT
    ):
        return
    if access_selectors.has_permission(
        user, GrantablePermission.SIDEQUEST_REVIEW, context=access_selectors.NO_CONTEXT
    ):
        return
    raise errors.forbidden("Event Coordinators need SIDEQUEST_MANAGE or SIDEQUEST_REVIEW to view boards.")


class ParticipantLeaderboardView(APIView):
    """`GET /api/sidequest/leaderboard?day=&activity_id=&tier_id=` (participant only; FR-SQ-59..66)."""

    permission_classes = [IsAuthenticated, CanViewParticipantBoard]

    def get(self, request):
        day = _resolve_day_param(request.query_params.get("day"))
        activity_id = _parse_optional_pos_int(request.query_params.get("activity_id"), "activity_id")
        tier_id = _parse_optional_pos_int(request.query_params.get("tier_id"), "tier_id")
        return ok(
            leaderboard.boards_for_day(
                day_number=day,
                activity_id=activity_id,
                tier_id=tier_id,
                viewer=request.user,
                staff_mode=False,
            )
        )


class StaffLeaderboardView(APIView):
    """`GET /api/staff/sidequest/leaderboards?day=&activity_id=&tier_id=` (approved + provisional)."""

    permission_classes = [IsAuthenticated, CanViewStaffBoards]

    def get(self, request):
        _check_ec_board_scope(request.user)
        day = _resolve_day_param(request.query_params.get("day"))
        activity_id = _parse_optional_pos_int(request.query_params.get("activity_id"), "activity_id")
        tier_id = _parse_optional_pos_int(request.query_params.get("tier_id"), "tier_id")
        return ok(
            leaderboard.boards_for_day(
                day_number=day,
                activity_id=activity_id,
                tier_id=tier_id,
                viewer=request.user,
                staff_mode=True,
            )
        )


class LeaderboardConfigListView(APIView):
    """`GET /api/admin/sidequest/leaderboards/config` (Admin or SideQuest Manager read)."""

    permission_classes = [IsAuthenticated, CanSettleDay]

    def get(self, request):
        return ok(leaderboard.list_configs())


class LeaderboardConfigUpdateView(APIView):
    """`PUT /api/admin/sidequest/leaderboards/config` (Admin only; reason required)."""

    permission_classes = [IsAuthenticated, CanConfigureRewards]

    def put(self, request):
        data = v.body_of(request, CONFIG_KEYS)
        activity_id = v.whole("activity_id", data.get("activity_id"), low=1, high=2_000_000_000)
        scope = data.get("scope")
        if not isinstance(scope, str):
            raise errors.invalid("scope", "Scope must be PER_TIER or COMBINED.")
        tier_id = v.whole_or_null("tier_id", data.get("tier_id"), low=1, high=2_000_000_000)
        prizes_enabled = data.get("prizes_enabled")
        if not isinstance(prizes_enabled, bool):
            raise errors.invalid("prizes_enabled", "prizes_enabled must be true or false.")
        rewards = data.get("rewards")
        if rewards is None:
            rewards = []
        if not isinstance(rewards, list):
            raise errors.invalid("rewards", "rewards must be a list of {rank, coins}.")
        tie_breaker = data.get("tie_breaker")
        if not isinstance(tie_breaker, str):
            raise errors.invalid("tie_breaker", "Provide a valid tie_breaker.")
        tie_payout = data.get("tie_payout")
        if not isinstance(tie_payout, str):
            raise errors.invalid("tie_payout", "Provide a valid tie_payout.")
        min_part = v.whole("min_participation", data.get("min_participation"), low=1, high=1000)
        local_time = _parse_local_time(data.get("settlement_local_time"))
        reason = v.reason_text(data.get("reason"), required=True)
        version = v.whole_or_null("version", data.get("version"), low=1, high=2_000_000_000)
        day_number = v.whole_or_null("day", data.get("day"), low=1, high=100)
        saved = leaderboard.configure_board(
            actor_id=request.user.pk,
            activity_id=activity_id,
            scope=scope,
            tier_id=tier_id,
            prizes_enabled=prizes_enabled,
            reward_table=rewards,
            tie_breaker=tie_breaker,
            tie_payout=tie_payout,
            min_participation=min_part,
            settlement_local_time=local_time,
            reason=reason,
            version=version,
            day_number=day_number,
            correlation_id=audit.new_correlation_id(),
            source_address=client_address(request),
        )
        return ok({"config": saved})


class DaySettlementPreviewView(APIView):
    """`GET /api/staff/sidequest/days/<int:day>/settlement` (dry-run blockers and projected payouts)."""

    permission_classes = [IsAuthenticated, CanSettleDay]

    def get(self, request, day: int):
        return ok({"preview": settlement.preview_settlement(day_number=day)})


class DaySettlementSettleView(APIView):
    """`POST /api/staff/sidequest/days/<int:day>/settle` (atomic day settlement + payout)."""

    permission_classes = [IsAuthenticated, CanSettleDay]

    def post(self, request, day: int):
        data = v.body_of(request, SETTLE_KEYS)
        confirm_total = v.whole("confirm_total", data.get("confirm_total"), low=0, high=1_000_000_000)
        reason = v.reason_text(data.get("reason") or "", required=False)
        out = settlement.settle_day(
            actor_id=request.user.pk,
            day_number=day,
            mode=SettlementMode.MANUAL,
            confirm_total=confirm_total,
            reason=reason,
            correlation_id=audit.new_correlation_id(),
            source_address=client_address(request),
        )
        return ok(
            {
                "settlement": {
                    "ref": out.settlement.ref,
                    "day": out.settlement.day_id,
                    "mode": out.settlement.settled_mode,
                    "settled_at": out.settlement.settled_at.isoformat(),
                    "standing_count": out.settlement.standing_count,
                    "payout_count": out.settlement.payout_count,
                    "payout_coins": out.settlement.payout_coins,
                    "replayed": out.replayed,
                    "excluded_incomplete": list(out.excluded_incomplete),
                }
            },
            status=http.HTTP_200_OK if out.replayed else http.HTTP_201_CREATED,
        )


class DayAmendmentsView(APIView):
    """`GET /api/staff/sidequest/days/<int:day>/amendments` (derived post-settlement amendments)."""

    permission_classes = [IsAuthenticated, CanSettleDay]

    def get(self, request, day: int):
        return ok(leaderboard.amendments_for_day(day_number=day))
