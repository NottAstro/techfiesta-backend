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
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from .limits import AnalyticsLimiter
from .permissions import CanManageInventory, CanViewAnalytics, CanViewCoinLedger, covering
from .reports import (
    circulation,
    common,
    dashboard,
    datasets,
    funnel,
    holds,
    indicators,
    oversight,
    records,
    staff,
)

EVENT_REF = re.compile(r"^EV-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
VENDOR_REF = re.compile(r"^VN-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
ITEM_REF = re.compile(r"^IT-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)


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


def _reference(params, name: str, pattern: re.Pattern, example: str) -> str | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    if not pattern.fullmatch(value):
        raise _invalid(name, f"Use a reference such as {example}.")
    return value


class _RecordsView(AnalyticsView):
    """A paged list of the records behind a figure. The count, the coin total and the page come from one
    snapshot."""

    def respond(self, request, queryset_of, page_query, row, coins_column: str):
        paginator = EnvelopePageNumberPagination()
        with common.snapshot() as snap:
            queryset = queryset_of()
            coins = records.total_coins(queryset, coins_column)
            page = paginator.paginate_queryset(page_query(queryset), request, view=self)
            rows = [row(item) for item in page]
        response = paginator.get_paginated_response(rows)
        response.data["computed_at"] = snap.iso()
        response.data["total_coins"] = coins
        return response


class RedemptionRecordsView(_RecordsView):
    permission_classes = [*AnalyticsView.permission_classes, CanManageInventory]

    def get(self, request):
        params = request.query_params
        vendor = _reference(params, "vendor", VENDOR_REF, "VN-ABCD2345")
        item = _reference(params, "item", ITEM_REF, "IT-ABCD2345")
        start, end = common.period_from(params)
        return self.respond(
            request,
            lambda: records.redemptions(vendor=vendor, item=item, start=start, end=end),
            records.redemption_page_query,
            records.redemption_row,
            "price_coins",
        )


class IssuedCoinRecordsView(_RecordsView):
    permission_classes = [*AnalyticsView.permission_classes, CanViewCoinLedger]

    def get(self, request):
        params = request.query_params
        line = _choice(params, "line", circulation.ISSUED_LINES)
        start, end = common.period_from(params)
        return self.respond(
            request,
            lambda: records.issued_entries(line=line, start=start, end=end),
            records.issued_page_query,
            records.issued_row,
            "balance_effect",
        )


class DatasetRecordsView(AnalyticsView):
    """`GET records/<dataset>`: the records behind a figure, under the capability that covers them too."""

    def get_permissions(self):
        found = datasets.DATASETS.get(self.kwargs["dataset"])
        extra = [] if found is None else [covering(found.capability)()]
        return [*super().get_permissions(), *extra]

    def get(self, request, dataset: str):
        found = datasets.DATASETS.get(dataset)
        if found is None:
            raise ApiError(ErrorCode.NOT_FOUND, "There is no such record list.", status=404)
        paginator = EnvelopePageNumberPagination()
        try:
            params = self._filters(request.query_params, found)
            with common.snapshot() as snap:
                listing = found.build(params)
                total, matched = listing.total_value(), listing.matched_value()
                page = paginator.paginate_queryset(listing.rows, request, view=self)
                rows = [listing.row(item) for item in page]
        except datasets.BadFilter as bad:
            raise _invalid(bad.field, str(bad)) from None
        response = paginator.get_paginated_response(rows)
        response.data["dataset"] = dataset
        response.data["title"] = found.title
        response.data["computed_at"] = snap.iso()
        response.data["columns"] = [{"key": k, "label": label, "unit": u} for k, label, u in listing.columns]
        response.data["total"] = total
        response.data["total_column"] = listing.total
        response.data["matched_column"] = listing.matched
        response.data["matched"] = matched
        return response

    @staticmethod
    def _filters(query, found) -> dict:
        """Only the dataset's own filters: a misspelt one is refused, never silently ignored."""
        params = {}
        for name, value in query.items():
            if name in ("page", "page_size"):
                continue
            if name not in found.filters:
                raise _invalid(name, "Not a filter of this list.")
            try:
                params[name] = found.filters[name](value)
            except datasets.BadFilter as bad:
                raise _invalid(name, str(bad)) from None
        for name in found.required:
            if name not in params:
                raise _invalid(name, "This filter is needed.")
        return params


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
