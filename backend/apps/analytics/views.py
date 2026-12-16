"""The analytics routes (plan A.3): GET only, Admin only, `Cache-Control: no-store`, every answer stamped with
`computed_at` (FR-ANL-4). Thin: the permission class runs first (so nothing is looked up for another role),
the query parameters are validated here, and one report function runs in one snapshot (AN-2).

These views never write (the snapshot is READ ONLY). They log no figure: the request log carries the route and
query parameters only (A.4).
"""

from __future__ import annotations

import re

from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.core.errors import ApiError, ErrorCode
from apps.core.responses import ok

from .limits import AnalyticsLimiter
from .permissions import CanViewAnalytics
from .reports import circulation, common, dashboard, funnel, holds, indicators, oversight, staff

EVENT_REF = re.compile(r"^EV-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)


class AnalyticsView(APIView):
    permission_classes = [IsAuthenticated, CanViewAnalytics]

    def check_throttles(self, request):
        """After the permission check (so a non-Admin is 403, not counted), one unit per request per Admin."""
        AnalyticsLimiter().consume(request.user.pk).enforce()

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED, "The request is invalid.", status=400, errors={field: message}
    )


def _choice(params, name: str, allowed) -> str | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    if value not in allowed:
        raise _invalid(name, "Not one of: " + ", ".join(allowed) + ".")
    return value


class DashboardGroupView(AnalyticsView):
    def get(self, request, group: str):
        build = dashboard.GROUPS.get(group)
        if build is None:
            raise ApiError(ErrorCode.NOT_FOUND, "There is no such dashboard group.", status=404)
        with common.snapshot() as snap:
            result = build(snap)
        return ok(
            {
                "group": group,
                "computed_at": snap.iso(),
                "figures": result.figures,
                "available": result.available,
                **result.extra,
            }
        )


class FunnelView(AnalyticsView):
    def get(self, request):
        event = request.query_params.get("event")
        if event is not None and not EVENT_REF.match(event):
            raise _invalid("event", "Use an event reference such as EV-ABCD2345.")
        with common.snapshot() as snap:
            events = funnel.report(snap, event_ref=event)
        if events is None:
            raise ApiError(ErrorCode.NOT_FOUND, "There is no such event.", status=404)
        return ok({"computed_at": snap.iso(), "events": events})


class CirculationView(AnalyticsView):
    def get(self, request):
        with common.snapshot() as snap:
            report = circulation.compute()
        return ok({"computed_at": snap.iso(), **report})


class HoldsView(AnalyticsView):
    def get(self, request):
        params = request.query_params
        kind = _choice(params, "kind", holds.KINDS)
        older = common.positive_int(params, "older_than_minutes", maximum=525_600)
        after = common.positive_int(params, "after", maximum=2**62)
        with common.snapshot() as snap:
            report = holds.report(snap, kind=kind, older_than_minutes=older, after=after)
        return ok({"computed_at": snap.iso(), **report})


class StaffActivityView(AnalyticsView):
    def get(self, request):
        params = request.query_params
        window = common.window_from(params)
        actor = common.positive_int(params, "actor", maximum=2**62)
        with common.snapshot() as snap:
            report = staff.activity(snap, window, actor_id=actor)
        return ok({"computed_at": snap.iso(), **report})


class CoinManagersView(AnalyticsView):
    def get(self, request):
        window = common.window_from(request.query_params)
        with common.snapshot() as snap:
            report = staff.coin_managers(snap, window)
        return ok({"computed_at": snap.iso(), **report})


class OversightView(AnalyticsView):
    def get(self, request):
        window = common.window_from(request.query_params)
        with common.snapshot() as snap:
            report = oversight.report(window)
        return ok({"computed_at": snap.iso(), **report})


class IndicatorsView(AnalyticsView):
    def get(self, request):
        params = request.query_params
        kind = _choice(params, "kind", indicators.KINDS)
        # a floor of 2 (review L4): a threshold of 1 would list every participant who did the thing once.
        # Only an indicator whose single occurrence is itself the signal lowers it (terminal_mismatch).
        floor = indicators.MINIMUM_THRESHOLDS.get(kind, 2)
        threshold = common.positive_int(params, "threshold", minimum=floor, maximum=100_000)
        if threshold is not None and kind is None:
            raise _invalid("kind", "Choose the indicator the threshold applies to.")
        window = common.window_from(params)
        with common.snapshot() as snap:
            report = indicators.report(snap, window, kind=kind, threshold=threshold)
        return ok({"computed_at": snap.iso(), **report})
