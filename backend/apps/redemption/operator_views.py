"""Admin routes for assigning and ending Volunteer stall operators (4.12b2 §D.3; ED-C16, O-2)."""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.responses import ok

from .services import operators
from .views import body_of

ManageVendors = requires(Capability.MANAGE_VENDORS, "Only an Admin may do this.")


class AdminVendorOperatorsView(APIView):
    """`GET`, `POST /api/admin/vendors/<ref>/operators` (`MANAGE_VENDORS`: Admin only)."""

    permission_classes = [IsAuthenticated, ManageVendors]

    def get(self, request, ref):
        with read_snapshot():
            rows = operators.list_for_vendor(vendor_ref=ref)
        return ok({"operators": rows})

    def post(self, request, ref):
        data = body_of(request, frozenset({"account_id", "reason"}))
        row = operators.assign(
            actor_id=request.user.pk,
            vendor_ref=ref,
            data=data,
            correlation_id=audit.new_correlation_id(),
        )
        return ok({"operator": operators.operator_json(row)}, status=201)


class AdminVendorOperatorEndView(APIView):
    """`POST /api/admin/vendors/<ref>/operators/<operator_ref>/end` (`MANAGE_VENDORS`: Admin only)."""

    permission_classes = [IsAuthenticated, ManageVendors]

    def post(self, request, ref, operator_ref):
        data = body_of(request, frozenset({"reason"}))
        row, replayed = operators.end(
            actor_id=request.user.pk,
            vendor_ref=ref,
            operator_ref=operator_ref,
            reason=data.get("reason"),
            correlation_id=audit.new_correlation_id(),
        )
        return ok({"operator": operators.operator_json(row), "replayed": replayed})
