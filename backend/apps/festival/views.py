"""The Admin configuration endpoint: `GET` / `PATCH /api/admin/config` (SRS §15.4a: "Admin only — audited
with before/after"; FR-CFG-12, FR-CFG-13, FR-DATA-18; AT-RBAC-01).

Thin: the service holds the lock, the version check, validation, history and audit. Refusals map as:
- invalid payload or values, a change of nothing (SD-43) → 400 `VALIDATION_FAILED`, per-field `errors`;
- a stale `version` (SD-38) → 409 `VALIDATION_FAILED` with `errors.version` (IMP-01: the catalogue has no
  conflict code, so the existing code carries the 409 and `errors.version` names what to refresh);
- any role other than Admin → 403 `FORBIDDEN`; anonymous → 401 `AUTHENTICATION_REQUIRED`.

Phase 4.1 adds `GET /api/fest` (public; SRS 15.3), and the campus and event-category lists under
`/api/admin/campuses` and `/api/admin/event-categories` (TB-36; `CONFIGURE_PLATFORM`; no `DELETE`, DP-16).
"""

from __future__ import annotations

from django.utils.http import parse_etags
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import catalogue, public, service
from .models import Campus, EventCategory
from .serializers import (
    CatalogueCreateSerializer,
    CatalogueUpdateSerializer,
    ConfigUpdateSerializer,
    catalogue_payload,
    config_payload,
)

ConfigurePlatform = requires(Capability.CONFIGURE_PLATFORM, "Only an Admin may do this.")  # SD-35


class AdminConfigView(APIView):
    permission_classes = [IsAuthenticated, ConfigurePlatform]

    def get(self, request):
        with read_snapshot():  # the row and the day labels from one committed state (4.1 review H L-2)
            return ok(config_payload(service.current_settings()))

    def patch(self, request):
        serializer = ConfigUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            service.update_settings(
                serializer.changes,
                expected_version=data["version"],
                actor=request.user,
                reason=data["reason"],
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
            )
        except service.StaleSettingsVersion as stale:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                "The configuration has changed since you loaded it. Reload it and try again.",
                status=409,
                errors={"version": f"The current version is {stale.current}."},
            ) from stale
        except service.SettingsValidationError as invalid:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, invalid.message, status=400, errors=invalid.errors
            ) from invalid
        # The state as committed now, read in one snapshot (4.1 review H L-2): this change, plus any change
        # another Admin committed since, with its version, so the next edit starts from what the screen shows.
        with read_snapshot():
            return ok(config_payload(service.current_settings()))


class FestView(APIView):
    """The public festival information: dates, days, information fields and the campus list."""

    # SRS 15.3, FR-API-16, FR-API-17; 4.1 S-7, S-12; SD-24. Operational notes are comments, not the docstring:
    # DRF's OPTIONS response publishes the view docstring to anonymous callers (4.1 security review L-2).
    # The body is the same for every caller; a strong ETag from the body, `Cache-Control: no-cache`, and 304
    # on a matching `If-None-Match`. No rate limit until slice 4.2a. An anonymous call creates no session.
    permission_classes = [AllowAny]

    def get(self, request):
        with read_snapshot():  # one committed state for the row, the labels and the campuses (H L-2)
            payload = public.fest_payload()
        etag = public.etag_for(payload)
        offered = request.META.get("HTTP_IF_NONE_MATCH", "")
        weak_stripped = {tag.removeprefix("W/") for tag in parse_etags(offered)}
        if offered.strip() == "*" or etag in weak_stripped:
            response = Response(status=status.HTTP_304_NOT_MODIFIED)
        else:
            response = ok({"fest": payload})
        response["ETag"] = etag
        response["Cache-Control"] = "no-cache"
        return response


def _catalogue_call(call):
    try:
        return call()
    except catalogue.CatalogueNotFound as missing:
        raise ApiError(ErrorCode.NOT_FOUND, "There is no such entry.", status=404) from missing
    except catalogue.CatalogueValidationError as invalid:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, invalid.message, status=400, errors=invalid.errors
        ) from invalid


def _active_filter(request, queryset):
    wanted = request.query_params.get("active")
    if wanted is None:
        return queryset
    if wanted not in ("true", "false"):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The filter is invalid.",
            status=400,
            errors={"active": "Use true or false."},
        )
    return queryset.filter(is_active=(wanted == "true"))


class CatalogueListView(APIView):
    """`GET`/`POST` for one list. Subclassed for campuses and event categories (S-10)."""

    permission_classes = [IsAuthenticated, ConfigurePlatform]
    model = Campus
    key = "campus"

    def get(self, request):
        queryset = _active_filter(request, self.model.objects.order_by("display_order", "name", "id"))
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([catalogue_payload(entry) for entry in page])

    def post(self, request):
        serializer = CatalogueCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        entry = _catalogue_call(
            lambda: catalogue.create_entry(
                self.model,
                name=data["name"],
                display_order=data.get("display_order", 0),
                reason=data["reason"],
                actor=request.user,
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
            )
        )
        return ok({self.key: catalogue_payload(entry)}, status=status.HTTP_201_CREATED)


class CatalogueDetailView(APIView):
    permission_classes = [IsAuthenticated, ConfigurePlatform]
    model = Campus
    key = "campus"

    def patch(self, request, pk: int):
        serializer = CatalogueUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entry = _catalogue_call(
            lambda: catalogue.update_entry(
                self.model,
                pk,
                changes=serializer.changes,
                reason=serializer.validated_data["reason"],
                actor=request.user,
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
            )
        )
        return ok({self.key: catalogue_payload(entry)})


class CampusListView(CatalogueListView):
    model, key = Campus, "campus"


class CampusDetailView(CatalogueDetailView):
    model, key = Campus, "campus"


class EventCategoryListView(CatalogueListView):
    model, key = EventCategory, "category"


class EventCategoryDetailView(CatalogueDetailView):
    model, key = EventCategory, "category"
