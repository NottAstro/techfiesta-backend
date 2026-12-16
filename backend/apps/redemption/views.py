"""The participant and stall routes of redemption (4.12a plan sections 6 and 8; FR-RDM-8 to 17; FR-API-6, 27).

Thin: each view admits its capability BEFORE any lookup (the permission class runs first), parses the body
into
named keyword arguments (never `**`, TD-49 (a)), calls one service and wraps the result. No stall route
accepts
a participant identifier, a QR or a token (FR-RDM-8): the stall sees a code or its own waiting list.
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability, role_has
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import payloads, selectors, tokens
from .errors import invalid, not_found
from .models import Allocation, Redemption
from .services import flow

RedeemCoins = requires(Capability.REDEEM_COINS, "Only a participant may redeem coins.")
OperateStall = requires(Capability.OPERATE_STALL, "Only a stall account may do this.")


class OperateAnyStall(BasePermission):
    """Admits the stall's Vendor account (`OPERATE_STALL`) or a Volunteer (`OPERATE_ASSIGNED_STALL`); the
    service still enforces a live operator assignment before any lookup (O-3, O-4)."""

    message = "Only a stall account or an assigned Volunteer may do this."

    def has_permission(self, request, view) -> bool:
        account = request.user
        return bool(
            account
            and account.is_authenticated
            and (
                role_has(account.role, Capability.OPERATE_STALL)
                or role_has(account.role, Capability.OPERATE_ASSIGNED_STALL)
            )
        )


IDEMPOTENCY_HEADER = "Idempotency-Key"


def body_of(request, allowed: frozenset[str]) -> dict:
    """The JSON object of a write: a mapping with no field outside `allowed` (a client time such as
    `confirmed_at` is therefore a 400, FR-SYS-9, FR-SYS-10)."""
    data = request.data
    if not isinstance(data, dict):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={"body": "Send a JSON object."},
        )
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={name: "Not a field of this request." for name in unknown},
        )
    return data


def _redemption_body(participant_id: int, ref: str, *, replayed: bool) -> dict:
    with read_snapshot():
        row = selectors.participant_redemption(participant_id, ref)
        if row is None:
            raise not_found("There is no such redemption.")
        return {
            "redemption": payloads.participant_redemption(row, selectors.database_now()),
            "replayed": replayed,
        }


# --- Participant routes
# ---------------------------------------------------------------------------------------


class ScanView(APIView):
    """`POST /api/redemptions/scan {token}`: the stall and its items."""

    permission_classes = [IsAuthenticated, RedeemCoins]

    def post(self, request):
        data = body_of(request, frozenset({"token"}))
        result = flow.scan(
            participant=request.user, token=data.get("token"), correlation_id=audit.new_correlation_id()
        )
        return ok(result)


class RedemptionsView(APIView):
    """`GET /api/redemptions` (own, newest first) and `POST /api/redemptions {token, item}`. `Idempotency-Key`
    is required on the POST; reuse it to retry the same body."""

    permission_classes = [IsAuthenticated, RedeemCoins]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(
                selectors.participant_redemptions(request.user.pk), request, view=self
            )
            now = selectors.database_now()
            rows = [payloads.participant_redemption(row, now) for row in page]
        return paginator.get_paginated_response(rows)

    def post(self, request):
        data = body_of(request, frozenset({"token", "item"}))
        outcome = flow.start(
            participant=request.user,
            token=data.get("token"),
            item_ref=data.get("item"),
            request_key=request.headers.get(IDEMPOTENCY_HEADER),
            correlation_id=audit.new_correlation_id(),
        )
        return ok(
            _redemption_body(request.user.pk, outcome.ref, replayed=outcome.replayed), status=outcome.status
        )


class RedemptionDetailView(APIView):
    """`GET /api/redemptions/<ref>` and `DELETE` (cancel a waiting redemption). Another participant's
    reference is a 404."""

    permission_classes = [IsAuthenticated, RedeemCoins]

    def get(self, request, ref):
        return ok(_redemption_body(request.user.pk, flow_ref(ref), replayed=False))

    def delete(self, request, ref):
        outcome = flow.cancel(participant=request.user, ref=ref, correlation_id=audit.new_correlation_id())
        return ok(_redemption_body(request.user.pk, outcome.ref, replayed=outcome.replayed))


def flow_ref(ref: str) -> str:
    from .constants import REF_PATTERNS

    if not REF_PATTERNS["redemption"].fullmatch(ref):
        raise not_found("There is no such redemption.")
    return ref


# --- Stall routes
# ---------------------------------------------------------------------------------------------


class StallView(APIView):
    """`GET /api/vendor/stall`: the stall's own details. The QR token never appears in JSON; `qr_rotated_at`
    is omitted for assigned Volunteer operators (§D.3)."""

    permission_classes = [IsAuthenticated, OperateAnyStall]

    def get(self, request):
        ctx = flow.stall_context(request.user)
        body = (
            payloads.vendor_operator_own(ctx.vendor)
            if ctx.role == ctx.OPERATOR
            else payloads.vendor_own(ctx.vendor)
        )
        return ok({"stall": body})


class StallQrView(APIView):
    """`GET /api/vendor/stall/qr.svg`: the stall's QR as an SVG, for a plain `<img src>` with the session
    cookie (no custom header). Never cached, never sniffed. Vendor-only (§2.4, O-5)."""

    permission_classes = [IsAuthenticated, OperateStall]

    def get(self, request):
        vendor = flow.stall_for(request.user)
        flow.require_open(vendor)
        response = HttpResponse(tokens.render_svg(vendor.qr_token), content_type="image/svg+xml")
        response["Cache-Control"] = "no-store, private"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'"
        return response


class HoldsView(APIView):
    """`GET /api/vendor/holds`: the waiting redemptions at this stall (polled; nothing is pushed, B-27)."""

    permission_classes = [IsAuthenticated, OperateAnyStall]

    def get(self, request):
        return ok({"results": flow.holds(stall_account=request.user)})


class LookupView(APIView):
    """`POST /api/vendor/redemptions/lookup {code}`: name, item and reference. Writes nothing."""

    permission_classes = [IsAuthenticated, OperateAnyStall]

    def post(self, request):
        flow.stall_context(request.user)  # 403 without a live stall, before anything is said about the body
        data = body_of(request, frozenset({"code"}))
        if "code" not in data:
            raise invalid("code", "Enter the code.")
        return ok(flow.lookup(stall_account=request.user, code=data["code"]))


class ConfirmView(APIView):
    """`POST /api/vendor/redemptions/confirm {redemption, code?}`. `Idempotency-Key` is required."""

    permission_classes = [IsAuthenticated, OperateAnyStall]

    def post(self, request):
        flow.stall_context(request.user)  # 403 without a live stall, before anything is said about the body
        data = body_of(request, frozenset({"redemption", "code"}))
        outcome = flow.confirm(
            stall_account=request.user,
            ref=data.get("redemption"),
            code=data.get("code"),
            request_key=request.headers.get(IDEMPOTENCY_HEADER),
            correlation_id=audit.new_correlation_id(),
        )
        row = Redemption.objects.get(ref=outcome.ref)
        return ok(
            {
                "redemption": {
                    "ref": row.ref,
                    "state": row.state,
                    "confirmed_at": payloads.iso(row.confirmed_at),
                    "method": row.confirm_method,
                },
                "replayed": outcome.replayed,
            }
        )


class VendorRedemptionsView(APIView):
    """`GET /api/vendor/redemptions?state=&method=&page=`: full stall list for Vendor (PRIMARY), own
    confirmations under the current assignment only for an assigned Volunteer (OPERATOR; O-5a)."""

    permission_classes = [IsAuthenticated, OperateAnyStall]

    def get(self, request):
        ctx = flow.stall_context(request.user)
        state = request.query_params.get("state")
        if state == "":
            state = None
        method = request.query_params.get("method")
        if method == "":
            method = None
        for field, val in (("state", state), ("method", method)):
            if val is not None and "\x00" in val:
                raise invalid(field, "Null bytes are not allowed.")
        if ctx.role == ctx.OPERATOR:
            if state is not None and state != "CONFIRMED":
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED,
                    "An assigned operator may only filter by CONFIRMED redemptions.",
                    status=400,
                    errors={"state": "Only CONFIRMED is accepted for stall operators."},
                    extra={"reason": "NOT_ACCEPTED"},
                )
        elif state is not None and state not in ("PENDING", "CONFIRMED", "CANCELLED", "EXPIRED"):
            raise invalid("state", "Use PENDING, CONFIRMED, CANCELLED or EXPIRED.")
        if method is not None and method not in ("CODE", "SELECTION"):
            raise invalid("method", "Use CODE or SELECTION.")

        if ctx.role == ctx.OPERATOR:
            if ctx.assignment is None:
                raise ApiError(ErrorCode.FORBIDDEN, "No live stall assignment.", status=403)
            qs = selectors.vendor_redemptions(
                ctx.vendor.pk,
                state="CONFIRMED",
                method=method,
                operator_account_id=request.user.pk,
                since=ctx.assignment.assigned_at,
            )
            include_operator = False
        else:
            qs = selectors.vendor_redemptions(ctx.vendor.pk, state=state, method=method)
            include_operator = True

        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(qs, request, view=self)
            rows = [payloads.vendor_redemption_row(row, include_operator=include_operator) for row in page]
        return paginator.get_paginated_response(rows)


class InventoryView(APIView):
    """`GET /api/vendor/inventory`: this stall's items and their free and reserved counts."""

    permission_classes = [IsAuthenticated, OperateAnyStall]

    def get(self, request):
        vendor = flow.stall_for(request.user)
        with read_snapshot():
            rows = [
                payloads.vendor_inventory_row(a.item, a)
                for a in Allocation.objects.filter(
                    vendor_id=vendor.pk, active=True, item__archived_at__isnull=True
                )
                .select_related("item")
                .order_by("item__name", "item_id")
            ]
        return ok({"results": rows})
