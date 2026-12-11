"""The predictions routes (slice 4.10 plan section 6; FR-PRD-2 to 22). Thin.

Each view checks its capability BEFORE any lookup (the permission class runs first, so an unknown market
reference never answers to a caller who may not ask: N-7), parses the body into named keyword arguments (never
`**`, TD-49 (a); an AST test checks it), calls one service, and wraps the result. Services hold every rule,
lock
and write. Reads run in one `read_snapshot()` (TD-36).

Admin routes need `MANAGE_PREDICTIONS` (Admin only: AT-PRD-13 refuses a Coin Manager); participant routes need
`PLACE_PREDICTIONS` (a participant, own data only: FR-PRD-22).
"""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import selectors, service
from . import serializers as ser
from . import validation as v
from .models import MarketState

ManagePredictions = requires(Capability.MANAGE_PREDICTIONS, "Only an Admin may manage prediction markets.")
PlacePredictions = requires(Capability.PLACE_PREDICTIONS, "Only a participant may stake on a market.")

IDEMPOTENCY_HEADER = "Idempotency-Key"
STAKE_FIELDS = frozenset({"outcome", "amount", "basis_version"})
OPEN_FIELDS = frozenset({"revision"})
CLOSE_FIELDS = frozenset({"revision", "reason"})
SETTLE_FIELDS = frozenset({"revision", "winning_outcome", "note"})
VOID_FIELDS = frozenset({"revision", "reason"})
MINE_STATES = ("active", "settled", "all")


def _admin_body(done: service.Done, *, created: bool = False) -> Response:
    payload = {"market": ser.admin_market(done.market), "replayed": done.replayed}
    if done.status == 202:
        payload["progress"] = selectors.progress(done.market.pk)
    return ok(payload, status=done.status)


# --- Participant ------------------------------------------------------------------------------------------


class MarketListView(APIView):
    """`GET /api/predictions/markets`: the OPEN markets the participant may stake on (FR-PRD-21)."""

    permission_classes = [IsAuthenticated, PlacePredictions]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            ids = selectors.visible_market_ids(request.user.pk)
            page = paginator.paginate_queryset(ids, request, view=self)
            markets = selectors.markets_by_id(list(page))
            outcomes = selectors.outcomes_for([m.pk for m in markets])
            mine = selectors.my_totals(request.user.pk, [m.pk for m in markets])
            shown = [m.pk for m in markets if m.show_totals]
            totals = selectors.outcome_totals(shown) if shown else {}
            rows = [
                ser.participant_market(m, outcomes[m.pk], mine=mine.get(m.pk), totals=totals) for m in markets
            ]
        return paginator.get_paginated_response(rows)


class StakeView(APIView):
    """`POST /api/predictions/markets/<ref>/stake` (FR-PRD-8 to 14). Send an `Idempotency-Key` header (8 to 64
    letters, digits, hyphens or underscores) and reuse it only to retry the SAME stake. A stake can never be
    withdrawn or amended (FR-PRD-13): no other method exists."""

    permission_classes = [IsAuthenticated, PlacePredictions]

    def post(self, request, ref: str):
        data = v.object_body(request.data, STAKE_FIELDS)
        staked = service.place_stake(
            participant_id=request.user.pk,
            market_ref=ref,
            outcome=data.get("outcome"),
            amount=data.get("amount"),
            basis_version=data.get("basis_version"),
            request_key=request.headers.get(IDEMPOTENCY_HEADER),
            correlation_id=audit.new_correlation_id(),
        )
        with read_snapshot():
            refs = selectors.entry_refs([staked.stake])
            mine = selectors.my_totals(request.user.pk, [staked.market.pk])
            stake = (
                type(staked.stake)
                .objects.select_related("market", "market__event", "outcome")
                .get(pk=staked.stake.pk)
            )
        total, positions = mine.get(staked.market.pk, (0, []))
        return ok(
            {
                "replayed": staked.replayed,
                "stake": ser.stake_row(stake, refs),
                "market": {
                    "id": staked.market.ref,
                    "mine": {
                        "total_staked": total,
                        "remaining": max(staked.market.max_stake - total, 0),
                        "outcomes": positions,
                    },
                },
            },
            status=201,
        )


class MineView(APIView):
    """`GET /api/predictions/mine?state=active|settled|all`: the participant's own stakes, newest first."""

    permission_classes = [IsAuthenticated, PlacePredictions]

    def get(self, request):
        which = v.enum_filter(request, "state", MINE_STATES) or "all"
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(
                selectors.my_stakes(request.user.pk, which), request, view=self
            )
            refs = selectors.entry_refs(list(page))
            rows = [ser.stake_row(stake, refs) for stake in page]
        return paginator.get_paginated_response(rows)


# --- Admin ------------------------------------------------------------------------------------------------


class AdminMarketListView(APIView):
    """`GET`/`POST /api/admin/predictions/markets`."""

    permission_classes = [IsAuthenticated, ManagePredictions]

    def get(self, request):
        state = v.enum_filter(request, "state", tuple(MarketState.values))
        event_id = v.positive_filter(request, "event")
        unresolved = v.boolean_filter(request, "unresolved")
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(
                selectors.admin_markets(state=state, event_id=event_id, unresolved=unresolved),
                request,
                view=self,
            )
            rows = [ser.admin_row(m, selectors.progress(m.pk)) for m in page]
        return paginator.get_paginated_response(rows)

    def post(self, request):
        done = service.create_market(
            actor_id=request.user.pk, data=request.data, correlation_id=audit.new_correlation_id()
        )
        return _admin_body(done)


class AdminMarketDetailView(APIView):
    """`GET`/`PATCH /api/admin/predictions/markets/<ref>`."""

    permission_classes = [IsAuthenticated, ManagePredictions]

    def get(self, request, ref: str):
        ref = v.market_ref(ref)
        with read_snapshot():
            market = service._market_or_404(ref)
            body = ser.admin_market(market)
        return ok({"market": body})

    def patch(self, request, ref: str):
        done = service.update_market(
            actor_id=request.user.pk, ref=ref, data=request.data, correlation_id=audit.new_correlation_id()
        )
        return _admin_body(done)


class AdminMarketOpenView(APIView):
    permission_classes = [IsAuthenticated, ManagePredictions]

    def post(self, request, ref: str):
        data = v.object_body(request.data, OPEN_FIELDS)
        done = service.open_market(
            actor_id=request.user.pk,
            ref=ref,
            revision=data.get("revision"),
            correlation_id=audit.new_correlation_id(),
        )
        return _admin_body(done)


class AdminMarketCloseView(APIView):
    permission_classes = [IsAuthenticated, ManagePredictions]

    def post(self, request, ref: str):
        data = v.object_body(request.data, CLOSE_FIELDS)
        done = service.close_market(
            actor_id=request.user.pk,
            ref=ref,
            revision=data.get("revision"),
            reason=data.get("reason"),
            correlation_id=audit.new_correlation_id(),
        )
        return _admin_body(done)


class AdminMarketSettleView(APIView):
    """202 while the resolution is being applied; 200 for a replay or a market with no stake."""

    permission_classes = [IsAuthenticated, ManagePredictions]

    def post(self, request, ref: str):
        data = v.object_body(request.data, SETTLE_FIELDS)
        done = service.declare(
            actor_id=request.user.pk,
            ref=ref,
            revision=data.get("revision"),
            winning_outcome=data.get("winning_outcome"),
            reason=data.get("note"),
            void=False,
            correlation_id=audit.new_correlation_id(),
        )
        return _admin_body(done)


class AdminMarketVoidView(APIView):
    permission_classes = [IsAuthenticated, ManagePredictions]

    def post(self, request, ref: str):
        data = v.object_body(request.data, VOID_FIELDS)
        done = service.declare(
            actor_id=request.user.pk,
            ref=ref,
            revision=data.get("revision"),
            winning_outcome=None,
            reason=data.get("reason"),
            void=True,
            correlation_id=audit.new_correlation_id(),
        )
        return _admin_body(done)
