"""The staff coin routes (4.4b plan section 6; FR-LDG-13 to 17; FR-API-6 at infrastructure scope).

Thin: each view checks its capability BEFORE any lookup (the permission class runs first, so an unknown
reference or Unique User ID never answers to a caller who may not ask), parses the body into named keyword
arguments (never `**`, TD-49 (a)), calls one service in `corrections.py`, and wraps the result. The services
hold every rule, lock and write.

Capabilities: `VIEW_COIN_LEDGER` for the lookups, `ADJUST_COINS` to request, list and cancel,
`APPROVE_COIN_ADJUSTMENTS` (Admin only) to approve and reject. There is no rate limit on these staff
routes, as on the other staff routes (review L-7, recorded as a risk).
"""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import corrections, selectors, staff_selectors
from .corrections import Kind
from .staff_serializers import (
    entry_payload,
    history_row,
    participant_payload,
    request_payload,
    write_payload,
)
from .types import AdjustmentKind, RequestState

ViewCoinLedger = requires(Capability.VIEW_COIN_LEDGER, "Only a Coin Manager or an Admin may do this.")
AdjustCoins = requires(Capability.ADJUST_COINS, "Only a Coin Manager or an Admin may do this.")
ApproveAdjustments = requires(Capability.APPROVE_COIN_ADJUSTMENTS, "Only an Admin may do this.")

ADJUST_FIELDS = frozenset(
    {"unique_user_id", "kind", "amount", "reason", "direction", "linked_transaction_id"}
)
REVERSAL_FIELDS = frozenset({"transaction_id", "reason", "gateway_reason", "evidence_payment"})
IDEMPOTENCY_HEADER = "Idempotency-Key"


def _body(request, allowed: frozenset[str]) -> dict:
    """The JSON object of a write: a mapping with no field outside `allowed` (a misspelt field never silently
    does nothing)."""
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


def _not_found(message: str) -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404)


def _filter(request, name: str, allowed: set[str]) -> str | None:
    """An exact enumeration filter, or None; anything else is 400 before any query."""
    value = request.query_params.get(name)
    if value is None:
        return None
    if value not in allowed:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The filter is invalid.",
            status=400,
            errors={name: "Use one of: " + ", ".join(sorted(allowed)) + "."},
        )
    return value


# --- Requests -----------------------------------------------------------------------------------------------


class AdjustView(APIView):
    """`POST /api/admin/coins/adjust`: 201 when applied at once, 202 when it waits for an Admin.

    `reason` is the staff reason the participant sees on the entry in their coin history (SD-116): the portal
    tells staff "The participant sees this reason". Send an `Idempotency-Key` header (8 to 64 letters, digits,
    hyphens or underscores); reuse it to retry the same body."""

    permission_classes = [IsAuthenticated, AdjustCoins]

    def post(self, request):
        data = _body(request, ADJUST_FIELDS)
        outcome = corrections.request_adjustment(
            actor_id=request.user.pk,
            unique_user_id=data.get("unique_user_id"),
            kind=data.get("kind"),
            amount=data.get("amount"),
            reason=data.get("reason"),
            direction=data.get("direction"),
            linked_transaction_id=data.get("linked_transaction_id"),
            request_key=request.headers.get(IDEMPOTENCY_HEADER),
            correlation_id=audit.new_correlation_id(),
        )
        return Response(write_payload(outcome, Kind.ADJUSTMENT), status=outcome.status)


class ReversalListCreateView(APIView):
    """`GET`/`POST /api/admin/coins/reversals`.

    `reason` is shown to the participant on the reversal entry (SD-116: "The participant sees this reason").
    `Idempotency-Key` is required on the POST, as for an adjustment."""

    permission_classes = [IsAuthenticated, AdjustCoins]

    def get(self, request):
        return _list(self, request, Kind.REVERSAL)

    def post(self, request):
        data = _body(request, REVERSAL_FIELDS)
        outcome = corrections.request_reversal(
            actor_id=request.user.pk,
            transaction_id=data.get("transaction_id"),
            reason=data.get("reason"),
            gateway_reason=data.get("gateway_reason"),
            evidence_payment=data.get("evidence_payment"),
            request_key=request.headers.get(IDEMPOTENCY_HEADER),
            correlation_id=audit.new_correlation_id(),
        )
        return Response(write_payload(outcome, Kind.REVERSAL), status=outcome.status)


class AdjustmentListView(APIView):
    """`GET /api/admin/coins/adjustments?state=&kind=`."""

    permission_classes = [IsAuthenticated, AdjustCoins]

    def get(self, request):
        return _list(self, request, Kind.ADJUSTMENT)


def _list(view, request, kind: Kind) -> Response:
    state = _filter(request, "state", {s.value for s in RequestState})
    adjustment_kind = (
        _filter(request, "kind", {k.value for k in AdjustmentKind}) if kind == Kind.ADJUSTMENT else None
    )
    paginator = EnvelopePageNumberPagination()
    with read_snapshot():
        queryset = staff_selectors.requests_queryset(
            kind, viewer=request.user, state=state, adjustment_kind=adjustment_kind
        )
        page = paginator.paginate_queryset(queryset, request, view=view)
        rows = [request_payload(row, kind) for row in page]
    return paginator.get_paginated_response(rows)


# --- Decisions ----------------------------------------------------------------------------------------------


class _DecisionView(APIView):
    """`POST .../<ref>/approve`, `/reject` or `/cancel`. Subclasses name the table and the verb."""

    table: Kind
    verb: str
    fields: frozenset[str]
    permission_classes = [IsAuthenticated, ApproveAdjustments]

    def post(self, request, ref):
        data = _body(request, self.fields)
        outcome = self.decide(request, ref, data)
        return Response(write_payload(outcome, self.table), status=outcome.status)

    def decide(self, request, ref, data):  # pragma: no cover  (overridden)
        raise NotImplementedError


class _ApproveView(_DecisionView):
    verb = "approve"
    fields = frozenset({"note"})

    def decide(self, request, ref, data):
        return corrections.approve(
            actor_id=request.user.pk,
            table=self.table,
            ref=ref,
            note=data.get("note"),
            correlation_id=audit.new_correlation_id(),
        )


class _RejectView(_DecisionView):
    """A rejection's `reason` is for staff only: a participant never sees it (SD-116)."""

    verb = "reject"
    fields = frozenset({"reason"})

    def decide(self, request, ref, data):
        return corrections.reject(
            actor_id=request.user.pk,
            table=self.table,
            ref=ref,
            reason=data.get("reason"),
            correlation_id=audit.new_correlation_id(),
        )


class _CancelView(_DecisionView):
    """A cancellation's `reason` is for staff only: a participant never sees it (SD-116)."""

    verb = "cancel"
    fields = frozenset({"reason"})
    permission_classes = [IsAuthenticated, AdjustCoins]  # the requester only, judged by the service

    def decide(self, request, ref, data):
        return corrections.cancel(
            actor_id=request.user.pk,
            table=self.table,
            ref=ref,
            reason=data.get("reason"),
            correlation_id=audit.new_correlation_id(),
        )


class AdjustmentApproveView(_ApproveView):
    table = Kind.ADJUSTMENT


class AdjustmentRejectView(_RejectView):
    table = Kind.ADJUSTMENT


class AdjustmentCancelView(_CancelView):
    table = Kind.ADJUSTMENT


class ReversalApproveView(_ApproveView):
    table = Kind.REVERSAL


class ReversalRejectView(_RejectView):
    table = Kind.REVERSAL


class ReversalCancelView(_CancelView):
    table = Kind.REVERSAL


# --- Lookups ------------------------------------------------------------------------------------------------


class ParticipantView(APIView):
    """`GET /api/admin/coins/participants/<unique_user_id>`: name, state, balances, holds, open requests."""

    permission_classes = [IsAuthenticated, ViewCoinLedger]

    def get(self, request, unique_user_id):
        with read_snapshot():
            account = staff_selectors.participant(unique_user_id)
            if account is None:
                raise _not_found("There is no such participant.")
            adjustments, reversals = staff_selectors.open_request_refs(account)
            body = participant_payload(
                account,
                selectors.balance_row(account.pk),
                staff_selectors.active_holds(account),
                adjustments,
                reversals,
            )
        return ok(body)


class ParticipantHistoryView(APIView):
    """`GET /api/admin/coins/participants/<unique_user_id>/history`: every entry, newest first."""

    permission_classes = [IsAuthenticated, ViewCoinLedger]

    def get(self, request, unique_user_id):
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            account = staff_selectors.participant(unique_user_id)
            if account is None:
                raise _not_found("There is no such participant.")
            page = paginator.paginate_queryset(staff_selectors.history(account), request, view=self)
            links = staff_selectors.links_for([entry.pk for entry in page])
            rows = [history_row(entry, links) for entry in page]
        return paginator.get_paginated_response(rows)


class EntryView(APIView):
    """`GET /api/admin/coins/entries/<transaction_id>`: one entry, and whether a reversal is possible."""

    permission_classes = [IsAuthenticated, ViewCoinLedger]

    def get(self, request, transaction_id):
        with read_snapshot():
            entry = staff_selectors.entry(transaction_id)
            if entry is None:
                raise _not_found("There is no such transaction.")
            links = staff_selectors.links_for([entry.pk])
            obstacle, open_request = staff_selectors.reversal_status(entry)
            body = entry_payload(
                entry,
                links,
                obstacle=obstacle,
                open_request=open_request,
                preview=staff_selectors.preview(entry),
            )
        return ok(body)
