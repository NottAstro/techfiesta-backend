"""The announcement routes (slice 4.7b1 plan section 8; FR-CNT-6 to FR-CNT-11, FR-CNT-16). Thin.

Each view checks its capability BEFORE any lookup (the permission class runs first, so an unknown
reference never
answers to a caller who may not ask), parses the body into named keyword arguments (never `**`), calls one
service and wraps the result. Admin routes need `MANAGE_ANNOUNCEMENTS` (Admin only: §2.4 "Publish
announcements", ED-35, ED-C16); the dashboard feed needs `MANAGE_OWN_NOTIFICATIONS` (a participant). The
public
list is anonymous and answers only through `public_json`. Operational notes are comments, not docstrings: DRF
publishes a view's docstring through OPTIONS, to anonymous callers on public routes."""

from __future__ import annotations

from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.public_content import public_json
from apps.core.responses import ok
from apps.events import validation as v
from apps.festival.registry import ValueProblems
from apps.notifications.models import EmailLog, EmailState

from . import announcement_email, announcement_public, announcement_serializers, announcements
from .models import Announcement, AnnouncementDispatch, AnnouncementSeverity

ManageAnnouncements = requires(Capability.MANAGE_ANNOUNCEMENTS, "Only an Admin may do this.")
OwnNotifications = requires(
    Capability.MANAGE_OWN_NOTIFICATIONS, "Only a participant has an announcement feed."
)
UNPUBLISH_FIELDS = frozenset({"version", "reason"})


def _filters_refused(problem: ValueProblems) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED, "The filter is invalid.", status=400, errors=dict(problem.errors)
    )


def _enum_filter(request, name: str, allowed: tuple[str, ...]) -> str | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if raw not in allowed:
        raise v.field_error(name, f"Must be one of: {', '.join(allowed)}.")
    return raw


def _int_filter(request, name: str) -> int | None:
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if not raw.isascii() or not raw.isdigit() or not 1 <= int(raw) <= v.MAX_STORABLE:
        raise v.field_error(name, "Must be a positive whole number.")
    return int(raw)


def _no_store(response):
    response["Cache-Control"] = "private, no-store"
    return response


# --- public and dashboard reads ---------------------------------------------------------------------------


class PublicAnnouncementsView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        def build():
            try:
                event = announcement_public.parse_event_filter(request.query_params.get("event"))
                severity = announcement_public.parse_severity_filter(request.query_params.get("severity"))
            except ValueProblems as problem:
                raise _filters_refused(problem) from problem
            paginator = announcement_public.AnnouncementPagination()
            page = paginator.paginate_queryset(
                announcement_public.active_queryset(event_slug=event, severity=severity), request, view=self
            )
            return paginator.body(announcement_public.public_rows(list(page)))

        return public_json(request, build)


class DashboardAnnouncementsView(APIView):
    permission_classes = [IsAuthenticated, OwnNotifications]

    def get(self, request):
        try:
            mine = announcement_public.parse_mine_filter(request.query_params.get("mine"))
        except ValueProblems as problem:
            raise _filters_refused(problem) from problem
        paginator = announcement_public.AnnouncementPagination()
        with read_snapshot():
            queryset = announcement_public.active_queryset()
            confirmed_all: set[int] = set()
            if mine:
                candidate_event_ids = list(
                    queryset.filter(event_id__isnull=False).values_list("event_id", flat=True).distinct()
                )
                confirmed_all = announcement_public.confirmed_event_ids_for(
                    request.user.pk, candidate_event_ids
                )
                queryset = queryset.filter(event_id__in=confirmed_all) if confirmed_all else queryset.none()
            page = list(paginator.paginate_queryset(queryset, request, view=self))
            items = announcement_public.public_rows(page)
            confirmed_page = (
                confirmed_all
                if mine
                else announcement_public.confirmed_event_ids_for(
                    request.user.pk, (row.event_id for row in page if row.event_id is not None)
                )
            )
            status = announcement_email.email_status(
                request.user.pk, page, confirmed_event_ids=confirmed_page
            )
            for row, item in zip(page, items, strict=True):
                item["email"] = status[row.pk]
                item["for_my_events"] = row.event_id is not None and row.event_id in confirmed_page
            response = paginator.get_paginated_response(items)
        return _no_store(response)


# --- Admin ------------------------------------------------------------------------------------------------


def _found(ref: str) -> Announcement:
    row = Announcement.objects.filter(ref=ref).first()
    if row is None:
        raise v.not_found("There is no such announcement.")
    return row


def _body_of(ref: str) -> dict:
    with read_snapshot():
        return announcement_serializers.admin_rows([_found(ref)])[0]


def _with_warning(body: dict, payload: dict) -> dict:
    if body["email_dispatch"]:
        payload["email_warning"] = announcements.CAN_NOT_RECALL
    return payload


class AdminAnnouncementListView(APIView):
    permission_classes = [IsAuthenticated, ManageAnnouncements]

    def get(self, request):
        state = _enum_filter(request, "state", announcements.STATES)
        severity = _enum_filter(request, "severity", tuple(AnnouncementSeverity.values))
        event_id = _int_filter(request, "event_id")
        rows = Announcement.objects.all()
        if severity is not None:
            rows = rows.filter(severity=severity)
        if event_id is not None:
            rows = rows.filter(event_id=event_id)
        if state is not None:
            rows = _in_state(rows, state)
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = list(paginator.paginate_queryset(rows.order_by("-id"), request, view=self))
            return paginator.get_paginated_response(announcement_serializers.admin_rows(page))

    def post(self, request):
        row = announcements.create(
            actor_id=request.user.pk,
            data=request.data,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        body = _body_of(row.ref)
        return ok(_with_warning(body, {"announcement": body}), status=201)


def _in_state(rows, state: str):
    from django.db.models import Q
    from django.db.models.functions import Now

    now = Now()
    live_window = Q(published_at__lte=now) & (Q(expires_at__isnull=True) | Q(expires_at__gt=now))
    if state == announcements.UNPUBLISHED:
        return rows.filter(unpublished_at__isnull=False)
    rows = rows.filter(unpublished_at__isnull=True)
    if state == announcements.DRAFT:
        return rows.filter(published_at__isnull=True)
    if state == announcements.SCHEDULED:
        return rows.filter(published_at__gt=now)
    if state == announcements.LIVE:
        return rows.filter(live_window)
    return rows.filter(published_at__lte=now, expires_at__lte=now)  # EXPIRED


class AdminAnnouncementDetailView(APIView):
    permission_classes = [IsAuthenticated, ManageAnnouncements]

    def get(self, request, ref: str):
        return ok({"announcement": _body_of(ref)})

    def patch(self, request, ref: str):
        row, dispatched = announcements.update(
            actor_id=request.user.pk,
            ref=ref,
            data=request.data,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        body = _body_of(row.ref)
        payload = _with_warning(body, {"announcement": body})
        if dispatched:
            payload["email_notice"] = announcements.EDIT_NOTICE  # AN-13
        return ok(payload)


class AdminAnnouncementUnpublishView(APIView):
    permission_classes = [IsAuthenticated, ManageAnnouncements]

    def post(self, request, ref: str):
        data = request.data
        if not isinstance(data, dict):
            raise v.invalid({"body": "Send a JSON object."})
        v.reject_unknown(data, UNPUBLISH_FIELDS)
        result = announcements.unpublish(
            actor_id=request.user.pk,
            ref=ref,
            version=data.get("version"),
            reason=data.get("reason"),
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        payload = {"announcement": _body_of(result.row.ref), "replayed": result.replayed}
        notice = announcements.unpublish_notice(result)
        if notice is not None:
            payload["email_notice"] = notice
        return ok(payload)


class AdminAnnouncementDeliveriesView(APIView):
    permission_classes = [IsAuthenticated, ManageAnnouncements]

    def get(self, request, ref: str):
        state = _enum_filter(request, "state", tuple(EmailState.values))
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            row = _found(ref)
            dispatch = AnnouncementDispatch.objects.filter(announcement_id=row.pk).first()
            emails = EmailLog.objects.none()
            if dispatch is not None:
                emails = EmailLog.objects.filter(
                    correlation_id=dispatch.correlation_id, template="announcement"
                )
                if state is not None:
                    emails = emails.filter(state=state)
            page = list(paginator.paginate_queryset(emails.order_by("id"), request, view=self))
            return paginator.get_paginated_response(announcement_serializers.delivery_rows(page))
