"""Settlement, reconciliation and exports (4.12b1 plan section 4; FR-RDM-25 to 28, FR-ANL-18, 21, 22).

Thin, like the other redemption views: the capability is admitted first, the query values are validated
before any lookup, one service does the work. A Vendor sees only its own stall (the stall comes from the
session, never from the request). The exports are Admin only and audited.
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit.service import client_address
from apps.core.responses import ok

from .services import flow, settlement
from .views import OperateStall

ManageInventory = requires(Capability.MANAGE_INVENTORY, "Only a Coin Manager or an Admin may do this.")
ManageVendors = requires(Capability.MANAGE_VENDORS, "Only an Admin may do this.")


class VendorSettlementView(APIView):
    """`GET /api/vendor/settlement`: the stall's own count, coins, items and remaining stock (FR-RDM-26)."""

    permission_classes = [IsAuthenticated, OperateStall]

    def get(self, request):
        return ok({"settlement": settlement.vendor_settlement(flow.stall_for(request.user))})


class AdminSettlementView(APIView):
    """`GET /api/admin/redemption/settlement`: every stall's figures and the totals (FR-RDM-27)."""

    permission_classes = [IsAuthenticated, ManageInventory]

    def get(self, request):
        return ok(settlement.all_settlement())


class ReconciliationView(APIView):
    """`GET /api/admin/redemption/reconciliation?divergent=&vendor=`: coins debited against stock
    dispensed per stall and item, with a divergence flagged (FR-RDM-27, FR-ANL-18)."""

    permission_classes = [IsAuthenticated, ManageInventory]

    def get(self, request):
        divergent = settlement.parse_flag(request.query_params.get("divergent"), "divergent")
        vendor_ref = settlement.parse_vendor_ref(request.query_params.get("vendor"))
        return ok(settlement.reconcile(divergent=divergent, vendor_ref=vendor_ref))


class _CsvView(APIView):
    permission_classes = [IsAuthenticated, ManageVendors]
    filename = ""

    def perform_content_negotiation(self, request, force=False):
        # The Accept header is ignored: a 406 would leave the JSON envelope, and errors stay JSON.
        return JSONRenderer(), JSONRenderer.media_type

    def build(self, request) -> bytes:
        raise NotImplementedError

    def get(self, request):
        response = HttpResponse(self.build(request), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{self.filename}"'
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class SettlementExportView(_CsvView):
    """`GET /api/admin/redemption/export/settlement`: the reconciled settlement as CSV (Admin; audited)."""

    filename = "vendor-settlement.csv"

    def build(self, request) -> bytes:
        return settlement.export_settlement(actor=request.user, source_address=client_address(request))


class InventoryExportView(_CsvView):
    """`GET /api/admin/redemption/export/inventory`: every stock pool as CSV (Admin; audited)."""

    filename = "inventory.csv"

    def build(self, request) -> bytes:
        return settlement.export_inventory(actor=request.user, source_address=client_address(request))
