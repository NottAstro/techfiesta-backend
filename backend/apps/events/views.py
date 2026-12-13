"""The events API (SRS §15.4a; plan §6): exhibits, events, schedule, staff, lifecycle and blockers.

Thin: the services hold the locks, the rules, the audit and the refusals (an `ApiError` carries its status).
Each method names the capability that admits a role (`access.capabilities`); scope is decided in the service,
on the account as stored (FR-RBAC-6). Responses are built in one consistent snapshot. Operational notes are
comments, not docstrings: DRF publishes a view's docstring through OPTIONS.
"""

from __future__ import annotations

from django.db.models import Count, Q
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.public_content import public_json
from apps.core.responses import ok

from . import blockers, cancellation, feed, lifecycle, schedule, scope, service, staff, validation
from .models import EventState, ParentExhibit, RegisterableEvent
from .serializers import (
    assignment_payload,
    event_payload,
    event_summary,
    exhibit_payload,
    required,
    split,
    staff_entry,
)

ManageEvents = requires(Capability.MANAGE_EVENTS, "Only an Admin may do this.")
ViewEvents = requires(Capability.VIEW_EVENTS, "Only an Admin or an Event Coordinator may do this.")
EditSchedule = requires(Capability.EDIT_EVENT_SCHEDULE, "Only an Admin or an Event Coordinator may do this.")
AssignStaff = requires(Capability.ASSIGN_EVENT_STAFF, "Only an Admin or an Event Coordinator may do this.")
DEFAULT_BLOCKER_TARGET = EventState.ADMIN_FINALIZED


class CapabilityByMethod:
    """Mixin: `IsAuthenticated` for every method plus the capability class of the request's method. HEAD and
    OPTIONS follow GET; on a route with no GET they follow the route's first declared method, so a role
    without that capability is refused rather than shown the metadata (4.3 security review L-2: deny by
    default). A method with no entry is answered 405 by DRF."""

    permission_classes = [IsAuthenticated]
    capabilities: dict[str, type] = {}

    def get_permissions(self):
        method = self.request.method.upper()
        if method in ("HEAD", "OPTIONS"):
            method = "GET" if "GET" in self.capabilities else next(iter(self.capabilities), "GET")
        extra = self.capabilities.get(method)
        return [IsAuthenticated(), *([extra()] if extra else [])]


def _meta(request):
    return {"correlation_id": audit.new_correlation_id(), "source_address": audit.client_address(request)}


def _bool_filter(request, name: str, *, default: str = "false") -> str:
    wanted = request.query_params.get(name, default)
    if wanted not in ("true", "false", "all"):
        raise validation.field_error(name, "Use true, false or all.")
    return wanted


def _filter_archived(request, queryset):
    wanted = _bool_filter(request, "archived")
    if wanted == "all":
        return queryset
    return queryset.filter(archived_at__isnull=(wanted == "false"))


def _int_filter(request, name: str) -> int | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if not raw.isascii() or not raw.isdigit() or int(raw) > validation.MAX_STORABLE:
        raise validation.field_error(name, "Must be a whole number.")
    return int(raw)


def _event_response(event_id: int, request, *, code: int = 200):
    with read_snapshot():
        body = event_payload(event_id, request.user)
    return ok({"event": body}, status=code)


def _exhibit_response(exhibit_id: int, *, code: int = 200):
    with read_snapshot():
        exhibit = ParentExhibit.objects.get(pk=exhibit_id)
        body = exhibit_payload(exhibit)
    return ok({"exhibit": body}, status=code)


def _event_or_404(pk: int) -> RegisterableEvent:
    event = RegisterableEvent.objects.filter(pk=pk).first()
    if event is None:
        raise validation.not_found("There is no such event.")
    return event


# --- Exhibits ----------------------------------------------------------------------------------------------


class ExhibitListView(CapabilityByMethod, APIView):
    capabilities = {"GET": ManageEvents, "POST": ManageEvents}

    def get(self, request):
        exhibits = ParentExhibit.objects.annotate(
            live_events=Count("events", filter=Q(events__archived_at__isnull=True))
        )
        exhibits = _filter_archived(request, exhibits)
        term = validation.search_term(request.query_params.get("q"))
        if term:
            exhibits = exhibits.filter(Q(title__icontains=term) | Q(slug__icontains=term))
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(
            exhibits.order_by("display_order", "title", "id"), request, view=self
        )
        return paginator.get_paginated_response([exhibit_payload(e, event_count=e.live_events) for e in page])

    def post(self, request):
        control, fields = split(request.data, {"reason"})
        exhibit = service.create_exhibit(
            fields, actor=request.user, reason=control.get("reason", ""), **_meta(request)
        )
        return _exhibit_response(exhibit.pk, code=status.HTTP_201_CREATED)


class ExhibitDetailView(CapabilityByMethod, APIView):
    capabilities = {"GET": ManageEvents, "PATCH": ManageEvents}

    def get(self, request, pk: int):
        with read_snapshot():
            exhibit = ParentExhibit.objects.filter(pk=pk).first()
            if exhibit is None:
                raise validation.not_found("There is no such exhibit.")
            body = exhibit_payload(exhibit)
        return ok({"exhibit": body})

    def patch(self, request, pk: int):
        control, fields = split(request.data, {"version", "reason", "confirm_slug_change"})
        required(control, "version")
        service.update_exhibit(
            pk,
            fields,
            version=control["version"],
            reason=control.get("reason", ""),
            confirm_slug_change=control.get("confirm_slug_change", False),
            actor=request.user,
            **_meta(request),
        )
        return _exhibit_response(pk)


class _ExhibitFlipView(CapabilityByMethod, APIView):
    capabilities = {"POST": ManageEvents}
    operation = staticmethod(service.archive_exhibit)

    def post(self, request, pk: int):
        control, extra = split(request.data, {"version", "reason"})
        validation.reject_unknown(extra, frozenset())
        required(control, "version", "reason")
        type(self).operation(
            pk, version=control["version"], reason=control["reason"], actor=request.user, **_meta(request)
        )
        return _exhibit_response(pk)


class ExhibitArchiveView(_ExhibitFlipView):
    operation = staticmethod(service.archive_exhibit)


class ExhibitRestoreView(_ExhibitFlipView):
    operation = staticmethod(service.restore_exhibit)


# --- Events ------------------------------------------------------------------------------------------------


class EventListView(CapabilityByMethod, APIView):
    capabilities = {"GET": ViewEvents, "POST": ManageEvents}

    def get(self, request):
        events = scope.visible_events(request.user).select_related("parent_exhibit", "category")
        wanted_state = request.query_params.get("state")
        if wanted_state is not None:
            if wanted_state not in EventState.values:
                raise validation.field_error("state", "Must be an event state.")
            events = events.filter(state=wanted_state)
        exhibit_id, category_id = _int_filter(request, "exhibit"), _int_filter(request, "category")
        if exhibit_id is not None:
            events = events.filter(parent_exhibit_id=exhibit_id)
        if category_id is not None:
            events = events.filter(category_id=category_id)
        events = _filter_archived(request, events)
        term = validation.search_term(request.query_params.get("q"))
        if term:
            events = events.filter(
                Q(title__icontains=term) | Q(slug__icontains=term) | Q(ref__icontains=term)
            )
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(events.order_by("-created_at", "-id"), request, view=self)
        return paginator.get_paginated_response([event_summary(e) for e in page])

    def post(self, request):
        control, fields = split(request.data, {"reason"})
        event = service.create_event(
            fields, actor=request.user, reason=control.get("reason", ""), **_meta(request)
        )
        return _event_response(event.pk, request, code=status.HTTP_201_CREATED)


class EventDetailView(CapabilityByMethod, APIView):
    capabilities = {"GET": ViewEvents, "PATCH": ManageEvents}

    def get(self, request, pk: int):
        event = _event_or_404(pk)
        scope.require_view(request.user, event)  # a Coordinator's other events: 403 (E-11)
        return _event_response(pk, request)

    def patch(self, request, pk: int):
        control, fields = split(request.data, {"version", "reason", "confirm_slug_change"})
        required(control, "version")
        service.update_event(
            pk,
            fields,
            version=control["version"],
            reason=control.get("reason", ""),
            confirm_slug_change=control.get("confirm_slug_change", False),
            actor=request.user,
            **_meta(request),
        )
        return _event_response(pk, request)


class EventScheduleView(CapabilityByMethod, APIView):
    capabilities = {"PUT": EditSchedule}

    def put(self, request, pk: int):
        control, extra = split(request.data, {"version", "reason", "slots"})
        validation.reject_unknown(extra, frozenset())
        required(control, "version", "slots")
        schedule.replace_schedule(
            pk,
            control["slots"],
            version=control["version"],
            reason=control.get("reason", ""),
            actor=request.user,
            **_meta(request),
        )
        return _event_response(pk, request)


class EventTransitionView(CapabilityByMethod, APIView):
    capabilities = {"POST": ManageEvents}

    def post(self, request, pk: int):
        control, extra = split(request.data, {"to", "expected_state", "reason"})
        validation.reject_unknown(extra, frozenset())
        required(control, "to", "expected_state")
        lifecycle.transition(
            pk,
            control["to"],
            expected_state=control["expected_state"],
            reason=control.get("reason", ""),
            actor=request.user,
            **_meta(request),
        )
        return _event_response(pk, request)


class _EventFlipView(CapabilityByMethod, APIView):
    capabilities = {"POST": ManageEvents}
    operation = staticmethod(service.archive_event)

    def post(self, request, pk: int):
        control, extra = split(request.data, {"version", "reason"})
        validation.reject_unknown(extra, frozenset())
        required(control, "version", "reason")
        type(self).operation(
            pk, version=control["version"], reason=control["reason"], actor=request.user, **_meta(request)
        )
        return _event_response(pk, request)


class EventArchiveView(_EventFlipView):
    operation = staticmethod(service.archive_event)


class EventRestoreView(_EventFlipView):
    operation = staticmethod(service.restore_event)


class EventCancelView(CapabilityByMethod, APIView):
    capabilities = {"POST": ManageEvents}

    # 4.6d1 (ED-10, RL-3): the dry run (200, nothing written), the cancellation (202) or its replay (200).
    def post(self, request, pk: int):
        outcome = cancellation.cancel_event(pk, request.data, actor=request.user, **_meta(request))
        event = outcome.event
        if outcome.dry_run:
            return ok(
                {
                    "dry_run": True,
                    "event": {
                        "id": event.ref,
                        "slug": event.slug,
                        "state": event.state,
                        "version": event.version,
                    },
                    "counts": outcome.counts,
                }
            )
        with read_snapshot():
            body = cancellation.progress(_event_or_404(pk))
        return ok(
            {"replayed": outcome.replayed, "cancellation": body},
            status=status.HTTP_200_OK if outcome.replayed else status.HTTP_202_ACCEPTED,
        )


class EventCancellationView(CapabilityByMethod, APIView):
    capabilities = {"GET": ManageEvents}

    def get(self, request, pk: int):
        with read_snapshot():
            body = cancellation.progress(_event_or_404(pk))
        return ok({"cancellation": body})


class EventBlockersView(CapabilityByMethod, APIView):
    capabilities = {"GET": ViewEvents}

    def get(self, request, pk: int):
        event = _event_or_404(pk)
        scope.require_view(request.user, event)
        target = request.query_params.get("target", DEFAULT_BLOCKER_TARGET)
        if target not in EventState.values:
            raise validation.field_error("target", "Must be an event state.")
        try:
            found = blockers.blockers_for(event, target)
        except blockers.BlockerProviderError as failed:
            raise validation.ApiError(
                validation.ErrorCode.SERVER_ERROR, "The event could not be checked for blockers.", status=500
            ) from failed
        return ok({"target": str(target), "blockers": [b.as_json() for b in found]})


class EventStaffView(CapabilityByMethod, APIView):
    capabilities = {"GET": ViewEvents, "POST": AssignStaff}

    def get(self, request, pk: int):
        event = _event_or_404(pk)
        viewer = scope.require_view(request.user, event)
        wanted = _bool_filter(request, "include_removed")
        if wanted == "true" and viewer.role != "ADMIN":
            raise validation.forbidden("Only an Admin may list removed assignments.")
        with read_snapshot():
            rows = staff.assignments_of(pk, include_removed=wanted == "true")
            body = [staff_entry(a, viewer, with_removal=True) for a in rows]
        return ok({"staff": body})

    def post(self, request, pk: int):
        control, extra = split(request.data, {"account_id", "reason"})
        validation.reject_unknown(extra, frozenset())
        required(control, "account_id")
        account_id = control["account_id"]
        if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id < 1:
            raise validation.field_error("account_id", "Must be a whole number of 1 or more.")
        assignment = staff.assign(
            pk, account_id, actor=request.user, reason=control.get("reason", ""), **_meta(request)
        )
        with read_snapshot():
            row = type(assignment).objects.select_related("account").get(pk=assignment.pk)
            body = assignment_payload(row, with_email=request.user.role == "ADMIN")
        return ok({"assignment": body}, status=status.HTTP_201_CREATED)


class EventStaffRemoveView(CapabilityByMethod, APIView):
    capabilities = {"POST": AssignStaff}

    def post(self, request, pk: int, assignment_id: int):
        control, extra = split(request.data, {"reason"})
        validation.reject_unknown(extra, frozenset())
        removed = staff.unassign(
            pk, assignment_id, actor=request.user, reason=control.get("reason", ""), **_meta(request)
        )
        with read_snapshot():
            row = type(removed).objects.select_related("account").get(pk=removed.pk)
            body = assignment_payload(row, with_email=request.user.role == "ADMIN", with_removal=True)
        return ok({"assignment": body})


# --- The public reads (anonymous; slice 4.2b EF-1) ----------------------------------------------------------
# GET and HEAD only, answered only through `public_json` (a registry test enforces it): the rate limit, one
# `read_snapshot()`, a strong ETag and the cache policy. No docstring: DRF publishes it through OPTIONS to
# anonymous callers. `?format=` and a bad `Accept` fail in DRF's content negotiation before the view, so those
# errors carry DRF's headers (4.2b L-2).


class PublicEventListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return public_json(request, lambda: feed.event_list(request, self))


class PublicEventDetailView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, slug: str):
        return public_json(request, lambda: feed.event_detail(slug))


class PublicScheduleView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return public_json(request, feed.schedule)
