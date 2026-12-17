"""Coin Manager / Admin top-up exceptions routes (4.11a2 §C.3, §C.4; VIEW_COIN_LEDGER)."""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.accounts.identifiers import UID_PATTERN
from apps.analytics.reports import circulation
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok
from apps.ledger import clock

from . import admin_selectors, admin_serializers, availability, refs, selectors
from .constants import State
from .errors import not_found

ConfigurePlatform = requires(Capability.CONFIGURE_PLATFORM, "Only an Admin may do this.")
ViewCoinLedger = requires(Capability.VIEW_COIN_LEDGER, "Only a Coin Manager or an Admin may do this.")
_ALLOWED_QUERY_PARAMS = frozenset({"state", "exception", "participant", "page", "page_size"})
_STATES = frozenset(s.value for s in State)


def _invalid(errors: dict[str, str], message: str = "The filter is invalid.") -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors=errors)


def _check_query_shape(request) -> None:
    unknown = sorted(set(request.query_params) - _ALLOWED_QUERY_PARAMS)
    if unknown:
        raise _invalid({name: "This field is not accepted." for name in unknown})
    duplicates = sorted(name for name in _ALLOWED_QUERY_PARAMS if len(request.query_params.getlist(name)) > 1)
    if duplicates:
        raise _invalid({name: "Send this parameter only once." for name in duplicates})
    for name in _ALLOWED_QUERY_PARAMS:
        value = request.query_params.get(name)
        if value is not None and "\x00" in value:
            raise _invalid({name: "Must not contain NUL bytes."})


def _enum_param(request, name: str, allowed: frozenset[str]) -> str | None:
    value = request.query_params.get(name)
    if value is None:
        return None
    if value not in allowed:
        raise _invalid({name: "Use one of: " + ", ".join(sorted(allowed)) + "."})
    return value


def _participant_param(request) -> str | None:
    value = request.query_params.get("participant")
    if value is None:
        return None
    if not value.isascii() or not UID_PATTERN.fullmatch(value.upper()):
        raise _invalid({"participant": "A Unique User ID looks like TF26-XXXXXXXX."})
    return value.upper()


class TopUpListView(APIView):
    """`GET /api/admin/topups?state=&exception=&participant=<Unique User ID>&page=`."""

    permission_classes = [IsAuthenticated, ViewCoinLedger]

    def get(self, request):
        _check_query_shape(request)
        state = _enum_param(request, "state", _STATES)
        exception = _enum_param(request, "exception", admin_selectors.EXCEPTION_FILTERS)
        participant_uid = _participant_param(request)
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            queryset = admin_selectors.topup_queryset(
                state=state, exception=exception, participant_uid=participant_uid
            )
            page = paginator.paginate_queryset(queryset, request, view=self)
            topup_ids = [row.pk for row in page]
            credit_ids = [row.credit_entry_id for row in page if row.credit_entry_id is not None]
            reversals = admin_selectors.reversals_for_credits(credit_ids)
            by_topup, counts = admin_selectors.payments_and_counts(topup_ids)
            rows = [
                admin_serializers.list_row(
                    row,
                    payments=by_topup.get(row.pk, ()),
                    counts=counts,
                    reversal=None if row.credit_entry_id is None else reversals.get(row.credit_entry_id),
                )
                for row in page
            ]
        return paginator.get_paginated_response(rows)


class AvailabilityView(APIView):
    """`GET /api/admin/topups/availability`: whether top-ups are on sale, why not, and the stock guard's
    figures (FR-TOP-6b). Participants are never told that the guard is the reason."""

    permission_classes = [IsAuthenticated, ConfigurePlatform]

    def get(self, request):
        with read_snapshot():
            stamp = selectors.settings_stamp()
            margin = stamp.stock_guard_margin_coins
            # The figures are shown while the guard is off too, so a margin can be chosen knowing them.
            spendable, stock_value = circulation.stock_guard_figures()
            shown = availability.check(
                rate=stamp.rate,
                coin_expiry_at=stamp.coin_expiry_at,
                closed_by_admin=stamp.closed_by_admin,
                stock_guard=None
                if margin is None
                else availability.StockGuard(margin, spendable, stock_value),
                instant=clock.posting_instant(),
            )
        return ok(
            {
                "topups": {
                    "open": shown.open,
                    "closed_reason": None if shown.closed_reason is None else shown.closed_reason.value,
                    "stock_guard": {
                        "margin_coins": margin,
                        "spendable_coins": spendable,
                        "stock_value_coins": stock_value,
                    },
                }
            }
        )


class TopUpDetailView(APIView):
    """`GET /api/admin/topups/<TU-ref>`."""

    permission_classes = [IsAuthenticated, ViewCoinLedger]

    def get(self, request, ref: str):
        if not refs.valid_ref(ref):
            raise not_found()
        with read_snapshot():
            topup = admin_selectors.topup_by_ref(ref)
            if topup is None:
                raise not_found()
            credit_ids = [] if topup.credit_entry_id is None else [topup.credit_entry_id]
            reversals = admin_selectors.reversals_for_credits(credit_ids)
            by_topup, counts = admin_selectors.payments_and_counts([topup.pk])
            payload = admin_serializers.detail_payload(
                topup,
                payments=by_topup.get(topup.pk, ()),
                counts=counts,
                reversal=None if topup.credit_entry_id is None else reversals.get(topup.credit_entry_id),
            )
        return ok({"topup": payload})
