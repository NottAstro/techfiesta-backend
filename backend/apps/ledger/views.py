"""The participant's coin routes (4.4a plan section 7; FR-API-25, FR-TOP-21). Thin: reads only."""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.core.db.snapshot import read_snapshot
from apps.core.pagination import EnvelopePageNumberPagination

from . import selectors
from .serializers import balance_payload, history_row

CanViewOwnCoins = requires(Capability.VIEW_OWN_COINS, "Only a participant has a coin balance.")


class BalanceView(APIView):
    """`GET /api/coins/balance`: confirmed balance, coins under hold, available coins and the coin expiry,
    read in one snapshot so the body is one committed state."""

    permission_classes = [IsAuthenticated, CanViewOwnCoins]

    def get(self, request):
        with read_snapshot():
            view = selectors.balance_row(request.user.pk)
            settings = selectors.coin_settings()
        return Response(balance_payload(view, settings))


class HistoryView(APIView):
    """`GET /api/coins/history`: the participant's own entries, newest first (page size 50, at most 200)."""

    permission_classes = [IsAuthenticated, CanViewOwnCoins]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():  # the count and the page from one committed state (LG-21, review L-6)
            page = paginator.paginate_queryset(selectors.history(request.user), request, view=self)
            rows = [history_row(entry) for entry in page]
        return paginator.get_paginated_response(rows)
