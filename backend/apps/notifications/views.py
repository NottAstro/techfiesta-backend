"""The Admin routes for email templates and the email log (4.7a plan §6, §7; FR-CNT-14, FR-CNT-15).

Thin: `template_versions` holds the transaction, the actor re-read, validation, the version check, the insert
and the audit record. Refusals map as:
- unregistered key -> 404 `NOT_FOUND`;
- refused text, or a change of nothing (SD-43) -> 400 `VALIDATION_FAILED` (no `errors` for a no-op);
- a stale `version`, or the loser of a race (ET-10) -> 409 `VALIDATION_FAILED` with `errors.version` (IMP-01);
- any role other than Admin -> 403 `FORBIDDEN`; anonymous -> 401 `AUTHENTICATION_REQUIRED`.
Templates need `CONFIGURE_PLATFORM`, the email log `VIEW_FULL_AUDIT` (ET-20): Admin only.
"""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok
from apps.events import validation

from . import email_log, preferences, serializers, template_versions
from .models import EmailTemplateVersion
from .templates import REGISTRY

ConfigurePlatform = requires(Capability.CONFIGURE_PLATFORM, "Only an Admin may do this.")
CanViewFullAudit = requires(Capability.VIEW_FULL_AUDIT, "Only an Admin may do this.")


def _call(operation):
    """Run a template operation, mapping its refusals onto the error envelope."""
    try:
        return operation()
    except template_versions.UnknownTemplate as missing:
        raise ApiError(ErrorCode.NOT_FOUND, "There is no such email template.", status=404) from missing
    except template_versions.StaleVersion as stale:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The template has changed since you loaded it. Reload it and try again.",
            status=409,
            errors={"version": f"The current version is {stale.current}."},
        ) from stale
    except template_versions.Invalid as invalid:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, invalid.message, status=400, errors=invalid.errors
        ) from invalid


def _template(key: str) -> dict:
    state = template_versions.current_state(key)
    return {"template": serializers.detail(REGISTRY[key], state)}


class TemplateListView(APIView):
    """`GET /api/admin/email-templates`: every registered template, in registry order."""

    permission_classes = [IsAuthenticated, ConfigurePlatform]

    def get(self, request):
        latest = {
            row.template_key: row
            for row in EmailTemplateVersion.objects.select_related("changed_by")
            .order_by("template_key", "-version")
            .distinct("template_key")
        }
        rows = [
            serializers.list_row(spec, template_versions.state_of(spec, latest.get(spec.key)))
            for spec in REGISTRY.values()
        ]
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response(page)


class TemplateDetailView(APIView):
    """`GET` and `PUT /api/admin/email-templates/:key`."""

    permission_classes = [IsAuthenticated, ConfigurePlatform]

    def get(self, request, key: str):
        return ok(_call(lambda: _template(key)))

    def put(self, request, key: str):
        serializer = serializers.TemplateSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        def save():
            template_versions.save(
                key,
                expected_version=data["version"],
                subject=data["subject"],
                body=data["body"],
                reason=data["reason"],
                actor_id=request.user.pk,
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
            )
            return _template(key)

        return ok(_call(save))


class TemplateResetView(APIView):
    """`POST /api/admin/email-templates/:key/reset`: a new version that uses the built-in text."""

    permission_classes = [IsAuthenticated, ConfigurePlatform]

    def post(self, request, key: str):
        serializer = serializers.TemplateResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        def reset():
            template_versions.reset(
                key,
                expected_version=data["version"],
                reason=data["reason"],
                actor_id=request.user.pk,
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
            )
            return _template(key)

        return ok(_call(reset))


class TemplatePreviewView(APIView):
    """`POST /api/admin/email-templates/:key/preview`: sample values, no write, no email, no mint (M-2)."""

    permission_classes = [IsAuthenticated, ConfigurePlatform]

    def post(self, request, key: str):
        serializer = serializers.TemplatePreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return ok({"preview": _call(lambda: template_versions.preview(key, data["subject"], data["body"]))})


class TemplateVersionsView(APIView):
    """`GET /api/admin/email-templates/:key/versions`: the history, newest first."""

    permission_classes = [IsAuthenticated, ConfigurePlatform]

    def get(self, request, key: str):
        rows = _call(lambda: template_versions.history(key))
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([serializers.version_row(row) for row in page])


class EmailLogView(APIView):
    """`GET /api/admin/email-log`: every email recorded, newest first (FR-CNT-14)."""

    permission_classes = [IsAuthenticated, CanViewFullAudit]

    def get(self, request):
        filters = serializers.EmailLogFilterSerializer(data=request.query_params)
        filters.is_valid(raise_exception=True)
        rows = email_log.listed(filters.validated_data)
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([serializers.email_log_row(row) for row in page])


# --- the participant's own preferences (4.7b1 AN-15) ----------------------------------------------------

ManageOwnNotifications = requires(
    Capability.MANAGE_OWN_NOTIFICATIONS, "Only a participant has email preferences."
)


def _preferences_body(value: bool, **extra) -> dict:
    return {
        "preferences": {"announcement_email": value},
        "always_sent": preferences.ALWAYS_SENT,
        **extra,
    }


class PreferencesView(APIView):
    """`GET` and `PUT /api/notifications/preferences`: the signed-in participant's own preferences. Turning
    announcement email off never affects account, sign-in code, registration or payment email."""

    permission_classes = [IsAuthenticated, ManageOwnNotifications]

    def get(self, request):
        response = ok(_preferences_body(preferences.announcement_email_for(request.user.pk)))
        response["Cache-Control"] = "private, no-store"
        return response

    def put(self, request):
        data = request.data
        if not isinstance(data, dict):
            raise validation.invalid({"body": "Send a JSON object."})
        validation.reject_unknown(data, {"announcement_email"})
        if "announcement_email" not in data:
            raise validation.field_error("announcement_email", "This field is required.")
        if not isinstance(data["announcement_email"], bool):
            raise validation.field_error("announcement_email", "Must be true or false.")
        value = data["announcement_email"]
        result = preferences.set_announcement_email(
            actor_id=request.user.pk,
            value=value,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        response = ok(
            _preferences_body(result.announcement_email, cancelled_pending=result.cancelled_pending)
        )
        response["Cache-Control"] = "private, no-store"
        return response
