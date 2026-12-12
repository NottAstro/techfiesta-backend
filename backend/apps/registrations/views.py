"""The participant's registration routes (plan section 9; FR-API-19a, 20, 20a, 20c, 30). Thin: parse, call a
service, shape the response. The capability is checked before any lookup (N-6), so a staff caller gets 403 on
a foreign ref, never a 404."""

from __future__ import annotations

import re

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination

from . import cancellation, checkout, selectors, serializers, staff
from . import selection as payload

CanRegister = requires(Capability.REGISTER_FOR_EVENTS, "Only a participant may register for events.")
CanViewStaff = requires(Capability.VIEW_EVENTS, "Only an Admin or an Event Coordinator may do this.")
CanCancel = requires(Capability.CANCEL_REGISTRATIONS, "Only an Admin may cancel a registration.")
CanViewOwn = requires(Capability.VIEW_OWN_REGISTRATIONS, "Only a participant has registrations.")
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$", re.ASCII)
KEY_MESSAGE = "An Idempotency-Key of 8 to 64 letters, digits, - or _ is required."
NOT_FOUND = "There is no such record."


def _not_found() -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)


class ValidateView(APIView):
    """`POST /api/registrations/validate`: the dry run (CK-10). Writes nothing, takes no lock."""

    permission_classes = [IsAuthenticated, CanRegister]

    def post(self, request):
        entries = payload.parse(request.data, require_total=False)
        result = checkout.validate(payer_id=request.user.pk, entries=entries)
        return Response(serializers.dry_run_json(result))


class RegistrationsView(APIView):
    permission_classes = [IsAuthenticated, CanRegister]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(
                selectors.registrations_of(request.user.pk), request, view=self
            )
            rows = [serializers.registration_json(r) for r in page]
        return paginator.get_paginated_response(rows)

    def post(self, request):
        """`POST /api/registrations`: submit a checkout (CK-11: the `Idempotency-Key` header is required)."""
        key = request.META.get("HTTP_IDEMPOTENCY_KEY")
        problems: dict[str, str] = {}
        if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
            problems["idempotency_key"] = KEY_MESSAGE
        try:
            entries = payload.parse(request.data, require_total=True)
        except ApiError as refused:
            problems.update(refused.errors)
            entries = None
        if problems:
            raise payload.invalid(problems)
        outcome = checkout.submit(
            payer_id=request.user.pk,
            entries=entries,
            request_key=key,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            items = selectors.line_items_of([outcome.order.pk])[outcome.order.pk]
            body = serializers.order_json(outcome.order, items)
        return Response({"ok": True, "replayed": outcome.replayed, "order": body}, status=201)


class RegistrationView(APIView):
    """`GET /api/registrations/<RG-ref>`: one of the caller's own registrations."""

    permission_classes = [IsAuthenticated, CanViewOwn]

    def get(self, request, ref: str):
        registration = selectors.registration_of(request.user.pk, ref)
        if registration is None:
            raise _not_found()
        return Response({"ok": True, "registration": serializers.registration_json(registration)})


class OrdersView(APIView):
    permission_classes = [IsAuthenticated, CanViewOwn]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = list(paginator.paginate_queryset(selectors.orders_of(request.user.pk), request, view=self))
            items = selectors.line_items_of([order.pk for order in page])
            rows = [serializers.order_json(order, items[order.pk]) for order in page]
        return paginator.get_paginated_response(rows)


class OrderView(APIView):
    """`GET /api/orders/<OR-ref>`: the order as it is now, with its history (FR-API-20c)."""

    permission_classes = [IsAuthenticated, CanViewOwn]

    def get(self, request, ref: str):
        with read_snapshot():
            order = selectors.order_of(request.user.pk, ref)
            if order is None:
                raise _not_found()
            items = selectors.line_items_of([order.pk])[order.pk]
            body = serializers.order_json(order, items, history=selectors.history_of(order.pk))
        return Response({"ok": True, "order": body})


class StaffRegistrationCancelView(APIView):
    """`POST /api/admin/registrations/<RG-ref>/cancel` (4.6d1 RL-9; FR-REG-35; Admin only). The capability is
    checked before any lookup, so a foreign reference is 403 for every other role."""

    permission_classes = [IsAuthenticated, CanCancel]

    def post(self, request, ref: str):
        outcome = cancellation.cancel_registration(
            ref,
            request.data,
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        reversal = outcome.reversal
        with read_snapshot():
            registration = staff.registration_for(request.user, ref)
            item = selectors.line_item_of_registration(registration.pk)
            history = selectors.history_of(registration.order_id)
            body = serializers.staff_detail_json(registration, item, history)
        return Response(
            {
                "ok": True,
                "replayed": outcome.replayed,
                "registration": body,
                "reversal": None
                if reversal is None
                else {
                    "reversal_id": reversal.reversal_id,
                    "amount": reversal.amount,
                    "recovered": reversal.recovered,
                    "shortfall": reversal.shortfall,
                },
                "place_returned": outcome.place_returned,
            }
        )


class StaffEventRegistrationsView(APIView):
    """`GET /api/admin/events/<id>/registrations?state=&q=&page=`: an event's registrations for staff (plan
    22). Capability first, then the event (404), then scope (403 for a Coordinator's foreign event)."""

    permission_classes = [IsAuthenticated, CanViewStaff]

    def get(self, request, pk: int):
        state = staff.parse_state(request.query_params.get("state"))
        term = staff.parse_search(request.query_params.get("q"))
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            event = staff.event_for(request.user, pk)
            page = paginator.paginate_queryset(
                staff.registrations_of_event(event, state=state, term=term), request, view=self
            )
            rows = [serializers.staff_row_json(r) for r in page]
            summary = serializers.staff_event_json(event)
        response = paginator.get_paginated_response(rows)
        response.data["event"] = summary
        return response


class StaffRegistrationView(APIView):
    """`GET /api/admin/registrations/<RG-ref>`: one registration for staff, in one snapshot."""

    permission_classes = [IsAuthenticated, CanViewStaff]

    def get(self, request, ref: str):
        with read_snapshot():
            registration = staff.registration_for(request.user, ref)
            item = selectors.line_item_of_registration(registration.pk)
            history = selectors.history_of(registration.order_id)
            body = serializers.staff_detail_json(registration, item, history)
        return Response({"ok": True, "registration": body})
