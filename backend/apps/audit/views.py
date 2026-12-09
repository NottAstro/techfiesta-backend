"""Audit reading endpoints (Task 13; FR-AUD-4, FR-AUD-5, AT-AUD-04; TB-33, I-15, C-14)."""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.core.pagination import EnvelopePageNumberPagination

from . import export, selectors
from .serializers import AuditFilterSerializer, OwnHistoryFilterSerializer, admin_row, own_row
from .service import client_address

CanViewFullAudit = requires(Capability.VIEW_FULL_AUDIT, "Only an Admin may do this.")
CanViewOwnHistory = requires(Capability.VIEW_OWN_HISTORY)


def _filters(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class OwnHistoryView(APIView):
    """`GET /api/audit/mine`: rows where the caller is the actor."""

    permission_classes = [IsAuthenticated, CanViewOwnHistory]

    def get(self, request):
        rows = selectors.own_history(request.user, _filters(OwnHistoryFilterSerializer, request))
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([own_row(row) for row in page])


class AuditListView(APIView):
    """`GET /api/admin/audit`: the full history, filtered."""

    permission_classes = [IsAuthenticated, CanViewFullAudit]

    def get(self, request):
        rows = selectors.admin_list(_filters(AuditFilterSerializer, request))
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([admin_row(row) for row in page])


class AuditExportView(APIView):
    """`GET /api/admin/audit/export`: the filtered history as CSV, itself audited (TB-33)."""

    permission_classes = [IsAuthenticated, CanViewFullAudit]

    def perform_content_negotiation(self, request, force=False):
        # The Accept header is ignored: a 406 would leave the JSON envelope; errors stay JSON.
        return JSONRenderer(), JSONRenderer.media_type

    def get(self, request):
        filters = _filters(AuditFilterSerializer, request)
        content = export.export_csv(filters, actor=request.user, source_address=client_address(request))
        response = HttpResponse(content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="audit-export.csv"'
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
