"""The Admin configuration endpoint: `GET` / `PATCH /api/admin/config` (SRS §15.4a: "Admin only — audited
with before/after"; FR-CFG-12, FR-CFG-13, FR-DATA-18; AT-RBAC-01).

Thin: the service holds the lock, the version check, validation, history and audit. Refusals map as:
- invalid payload or values, a change of nothing (SD-43) → 400 `VALIDATION_FAILED`, per-field `errors`;
- a stale `version` (SD-38) → 409 `VALIDATION_FAILED` with `errors.version` (IMP-01: the catalogue has no
  conflict code, so the existing code carries the 409 and `errors.version` names what to refresh);
- any role other than Admin → 403 `FORBIDDEN`; anonymous → 401 `AUTHENTICATION_REQUIRED`.
"""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.errors import ApiError, ErrorCode
from apps.core.responses import ok

from . import service
from .serializers import ConfigUpdateSerializer, config_payload

ConfigurePlatform = requires(Capability.CONFIGURE_PLATFORM, "Only an Admin may do this.")  # SD-35


class AdminConfigView(APIView):
    permission_classes = [IsAuthenticated, ConfigurePlatform]

    def get(self, request):
        return ok(config_payload(service.current_settings()))

    def patch(self, request):
        serializer = ConfigUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            updated = service.update_settings(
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
        return ok(config_payload(updated))
