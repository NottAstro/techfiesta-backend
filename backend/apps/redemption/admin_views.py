"""Staff routes for stalls, items, assignments, adjustments and the stock view (4.12a plan section 8;
FR-RDM-1 to 4, 6, 10, 18 to 24).

Thin, like `views.py`: the capability is admitted first (`MANAGE_INVENTORY` reads and edits items and stock,
`MANAGE_VENDORS` is the Admin's), the body is parsed into named keywords, and one service does the work.
"""

from __future__ import annotations

from django.db.models import Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import payloads, selectors
from .constants import CATEGORIES, REF_PATTERNS
from .errors import invalid, not_found
from .models import InventoryItem, StockMovement, Vendor
from .services import inventory, stalls
from .views import IDEMPOTENCY_HEADER, body_of

ManageInventory = requires(Capability.MANAGE_INVENTORY, "Only a Coin Manager or an Admin may do this.")
ManageVendors = requires(Capability.MANAGE_VENDORS, "Only an Admin may do this.")

VENDOR_CREATE_FIELDS = frozenset({"account_id", "stall_name", "location", "operating_hours"})
VENDOR_EDIT_FIELDS = frozenset({"stall_name", "location", "operating_hours", "version"})
_BOOLEANS = {"true": True, "false": False}


def _flag(request, name: str) -> bool | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if raw not in _BOOLEANS:
        raise invalid(name, "Use true or false.")
    return _BOOLEANS[raw]


def _enum(request, name: str, allowed: tuple[str, ...]) -> str | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if raw not in allowed:
        raise invalid(name, "Use one of: " + ", ".join(allowed) + ".")
    return raw


def _vendor_filter(request) -> str | None:
    raw = request.query_params.get("vendor")
    if raw is None:
        return None
    if not REF_PATTERNS["vendor"].fullmatch(raw):
        raise invalid("vendor", "Use a stall reference (VN-...).")
    return raw


class _Perms(APIView):
    """A view whose permission class depends on the method."""

    read = ManageInventory
    write = ManageVendors

    def get_permissions(self):
        cls = self.read if self.request.method in ("GET", "HEAD", "OPTIONS") else self.write
        return [IsAuthenticated(), cls()]


# --- Stalls
# ---------------------------------------------------------------------------------------------------


def _vendor_response(vendor: Vendor, *, status: int = 200) -> Response:
    return ok({"vendor": stalls.vendor_view(vendor)}, status=status)


class VendorsView(_Perms):
    """`GET /api/admin/vendors` (`MANAGE_INVENTORY`, paged) and `POST` (`MANAGE_VENDORS`)."""

    def get(self, request):
        state = _enum(request, "state", ("ACTIVE", "SUSPENDED"))
        queryset = selectors.vendors_with_counts().order_by("stall_name", "id")
        if state:
            queryset = queryset.filter(state=state)
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(queryset, request, view=self)
            rows = [stalls.vendor_json(row, row.account, row.item_count) for row in page]
        return paginator.get_paginated_response(rows)

    def post(self, request):
        data = body_of(request, VENDOR_CREATE_FIELDS)
        vendor = stalls.create_vendor(
            actor_id=request.user.pk, data=data, correlation_id=audit.new_correlation_id()
        )
        return _vendor_response(vendor, status=201)


class VendorView(_Perms):
    """`GET /api/admin/vendors/<ref>` and `PATCH` (with `version`)."""

    def get(self, request, ref):
        stalls.clean_ref(ref, "vendor")
        with read_snapshot():
            vendor = Vendor.objects.filter(ref=ref).first()
            if vendor is None:
                raise not_found("There is no such stall.")
            return _vendor_response(vendor)

    def patch(self, request, ref):
        data = body_of(request, VENDOR_EDIT_FIELDS)
        vendor = stalls.update_vendor(
            actor_id=request.user.pk, ref=ref, data=data, correlation_id=audit.new_correlation_id()
        )
        return _vendor_response(vendor)


class VendorStateView(APIView):
    """`POST /api/admin/vendors/<ref>/state {state, reason}`."""

    permission_classes = [IsAuthenticated, ManageVendors]

    def post(self, request, ref):
        data = body_of(request, frozenset({"state", "reason"}))
        vendor = stalls.set_state(
            actor_id=request.user.pk,
            ref=ref,
            state=data.get("state"),
            reason=data.get("reason"),
            correlation_id=audit.new_correlation_id(),
        )
        return _vendor_response(vendor)


class VendorQrRotateView(APIView):
    """`POST /api/admin/vendors/<ref>/qr/rotate {reason}`: the printed code stops working at once."""

    permission_classes = [IsAuthenticated, ManageVendors]

    def post(self, request, ref):
        data = body_of(request, frozenset({"reason"}))
        vendor = stalls.rotate_qr(
            actor_id=request.user.pk,
            ref=ref,
            reason=data.get("reason"),
            correlation_id=audit.new_correlation_id(),
        )
        return _vendor_response(vendor)


# --- Items
# ----------------------------------------------------------------------------------------------------


def _item_response(item: InventoryItem, *, status: int = 200) -> Response:
    return ok({"item": inventory.item_json(item)}, status=status)


class ItemsView(APIView):
    """`GET`, `POST /api/admin/inventory/items` (`MANAGE_INVENTORY`)."""

    permission_classes = [IsAuthenticated, ManageInventory]

    def get(self, request):
        category = _enum(request, "category", CATEGORIES)
        archived = _flag(request, "archived")
        queryset = InventoryItem.objects.order_by("name", "id")
        if category:
            queryset = queryset.filter(category=category)
        queryset = queryset.filter(archived_at__isnull=not archived) if archived is not None else queryset
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(queryset, request, view=self)
            rows = [inventory.item_json(item) for item in page]
        return paginator.get_paginated_response(rows)

    def post(self, request):
        data = body_of(request, inventory.ITEM_CREATE_FIELDS)
        item = inventory.create_item(
            actor_id=request.user.pk, data=data, correlation_id=audit.new_correlation_id()
        )
        return _item_response(item, status=201)


class ItemView(APIView):
    """`GET`, `PATCH /api/admin/inventory/items/<ref>` (`MANAGE_INVENTORY`; scope and threshold are
    Admin's)."""

    permission_classes = [IsAuthenticated, ManageInventory]

    def get(self, request, ref):
        if not REF_PATTERNS["item"].fullmatch(ref):
            raise not_found("There is no such item.")
        with read_snapshot():
            item = InventoryItem.objects.filter(ref=ref).first()
            if item is None:
                raise not_found("There is no such item.")
            return _item_response(item)

    def patch(self, request, ref):
        data = body_of(request, inventory.ITEM_EDIT_FIELDS)
        item = inventory.update_item(
            actor_id=request.user.pk, ref=ref, data=data, correlation_id=audit.new_correlation_id()
        )
        return _item_response(item)


class ItemVendorsView(APIView):
    """`PUT /api/admin/inventory/items/<ref>/vendors {vendors, reason?}` (`MANAGE_VENDORS`)."""

    permission_classes = [IsAuthenticated, ManageVendors]

    def put(self, request, ref):
        data = body_of(request, frozenset({"vendors", "reason"}))
        item = inventory.set_vendors(
            actor_id=request.user.pk, ref=ref, data=data, correlation_id=audit.new_correlation_id()
        )
        return _item_response(item)


class ItemAdjustmentsView(APIView):
    """`GET` (the movements, paged) and `POST /api/admin/inventory/items/<ref>/adjustments`
    (`MANAGE_INVENTORY`; `Idempotency-Key` required)."""

    permission_classes = [IsAuthenticated, ManageInventory]

    def get(self, request, ref):
        if not REF_PATTERNS["item"].fullmatch(ref):
            raise not_found("There is no such item.")
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            item = InventoryItem.objects.filter(ref=ref).first()
            if item is None:
                raise not_found("There is no such item.")
            queryset = (
                StockMovement.objects.filter(item_id=item.pk)
                .select_related("vendor")
                .exclude(Q(kind__in=("RESERVE", "RETURN", "DISPENSE")))
                .order_by("-created_at", "-id")
            )
            page = paginator.paginate_queryset(queryset, request, view=self)
            rows = [payloads.movement_row(movement) for movement in page]
        return paginator.get_paginated_response(rows)

    def post(self, request, ref):
        data = body_of(request, inventory.ADJUST_FIELDS)
        movement, item, replayed = inventory.adjust_stock(
            actor_id=request.user.pk,
            item_ref=ref,
            data=data,
            request_key=request.headers.get(IDEMPOTENCY_HEADER),
            correlation_id=audit.new_correlation_id(),
        )
        movement = StockMovement.objects.select_related("vendor").get(pk=movement.pk)
        return ok(
            {
                "movement": payloads.movement_row(movement),
                "item": inventory.item_json(item),
                "replayed": replayed,
            },
            status=200 if replayed else 201,
        )


class StockView(APIView):
    """`GET /api/admin/inventory/stock?low=&out=&archived=&vendor=&category=&page=`: one row per pool, with
    the
    low and out flags and a summary, read in one snapshot (TD-36; FR-RDM-24)."""

    permission_classes = [IsAuthenticated, ManageInventory]

    def get(self, request):
        low = _flag(request, "low")
        out = _flag(request, "out")
        archived = _flag(request, "archived")
        vendor = _vendor_filter(request)
        category = _enum(request, "category", CATEGORIES)
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            rows, summary = selectors.stock_rows(
                low=low, out=out, archived=bool(archived), vendor_ref=vendor, category=category
            )
            page = paginator.paginate_queryset(rows, request, view=self)
            response = paginator.get_paginated_response(list(page))
        response.data["summary"] = summary
        return response
