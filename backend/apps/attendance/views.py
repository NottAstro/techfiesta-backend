"""The check-in routes (plan 4.6e section 6; FR-API-31a, FR-API-31b). Thin: parse, call a service, shape the
answer. The capability is checked before any lookup (CI-4); the event scope is the service's, under its locks,
on the account as stored. Every response is `Cache-Control: no-store` (a card is personal)."""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.pagination import EnvelopePageNumberPagination
from apps.events import scope
from apps.events.models import RegisterableEvent
from apps.events.views import CapabilityByMethod

from . import selectors, serializers, service, validation
from .types import Method

CanCheckIn = requires(
    Capability.CHECK_IN_PARTICIPANTS, "Only an Admin, a Coordinator or a Volunteer may check people in."
)
CanManual = requires(
    Capability.RECORD_MANUAL_CHECKIN, "Only an Admin or an Event Coordinator may enter a manual check-in."
)
CanViewAttendance = requires(
    Capability.VIEW_ATTENDANCE, "Only an Admin or an Event Coordinator may see attendance."
)


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "private, no-store"
    return response


def _meta(request) -> dict:
    return {"correlation_id": audit.new_correlation_id(), "source_address": audit.client_address(request)}


def _session_key(request) -> str | None:
    session = getattr(request, "session", None)
    return getattr(session, "session_key", None)


def _envelope(result: dict) -> dict:
    return {"ok": True, **result}


class EventsView(APIView):
    """`GET /api/staff/checkin/events`: the events the caller may check people in at."""

    permission_classes = [IsAuthenticated, CanCheckIn]

    def get(self, request):
        with read_snapshot():
            rows = selectors.checkin_events(request.user)
        return _no_store(Response({"ok": True, "results": rows}))


class LookupView(APIView):
    """`POST /api/staff/checkin/lookup`: the key lookup (FR-API-31b). POST so the key never enters a URL."""

    permission_classes = [IsAuthenticated, CanCheckIn]

    def post(self, request):
        body = validation.lookup_body(request.data)
        result = service.lookup(actor_id=request.user.pk, body=body)
        return _no_store(Response(_envelope(result)))


class ScanView(APIView):
    """`POST /api/staff/checkin/scan`: a QR payload, or a registration ref with a key reason (B-1)."""

    permission_classes = [IsAuthenticated, CanCheckIn]

    def post(self, request):
        body = validation.scan_body(request.data)
        result = service.scan(
            actor_id=request.user.pk, body=body, session_key=_session_key(request), **_meta(request)
        )
        return _no_store(Response(_envelope(result)))


class ManualView(APIView):
    """`POST /api/staff/checkin/manual`: free-text manual check-in. Not a Volunteer (FR-REG-32)."""

    permission_classes = [IsAuthenticated, CanManual]

    def post(self, request):
        body = validation.manual_body(request.data)
        result = service.manual(
            actor_id=request.user.pk, body=body, session_key=_session_key(request), **_meta(request)
        )
        return _no_store(Response(_envelope(result)))


class AttendanceView(CapabilityByMethod, APIView):
    """`GET /api/admin/events/<id>/attendance`: the counts and the list (FR-REG-31, FR-REG-32)."""

    capabilities = {"GET": CanViewAttendance}

    def get(self, request, event_id: int):
        event = RegisterableEvent.objects.filter(pk=event_id).first()
        if event is None:
            raise validation.not_found("There is no such event.")
        scope.require_view(request.user, event)  # Admin, or the Coordinator assigned to this event
        method = request.query_params.get("method")
        if method is not None and method not in {m.value for m in Method}:
            raise validation.field_error("method", "Use QR, KEY or MANUAL.")
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = list(paginator.paginate_queryset(selectors.records(event.pk, method), request, view=self))
            rows = serializers.attendance_rows(page)
            counts = selectors.counts(event.pk)
        response = paginator.get_paginated_response(rows)
        response.data["event"] = serializers.event_head(event)
        response.data["counts"] = counts
        return _no_store(response)
