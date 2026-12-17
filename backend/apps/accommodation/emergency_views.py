"""The offline emergency sheet route (4.13d, owner decision D5). Kept apart from `export_views`, whose warden
export must stay free of welfare data.

`POST /api/admin/accommodation/emergency-sheet {reason}`: its own capability (Admin only), a written reason,
CSRF, 5 downloads per Admin per hour, and the audit row (with the notice to every other active Admin)
committed before a byte is returned. The response IS the .xlsx; it is never cached and never stored on the
server.
"""

from __future__ import annotations

import logging

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.errors import ApiError, ErrorCode

from . import emergency_sheet, validation, warden_export
from .errors import invalid
from .limits import SheetLimiter

logger = logging.getLogger("apps.accommodation")

CanDownloadSheet = requires(
    Capability.DOWNLOAD_ACCOMMODATION_EMERGENCY_SHEET, "Only an Admin downloads the emergency sheet."
)


class EmergencySheetView(APIView):
    permission_classes = [IsAuthenticated, CanDownloadSheet]

    def perform_content_negotiation(self, request, force=False):
        # The Accept header is ignored: a 406 would leave the JSON envelope; errors stay JSON.
        return JSONRenderer(), JSONRenderer.media_type

    def post(self, request):
        data = validation.body_of(request, frozenset({"reason"}))
        reason = validation.note(data.get("reason"), field="reason", required=True, high=500)
        if len(reason) < 5:
            raise invalid("reason", "Give a reason of at least 5 characters.")
        SheetLimiter().reserve(request.user.pk)
        built = emergency_sheet.build(admin_name=request.user.full_name)
        try:
            emergency_sheet.record_download(
                built, actor=request.user, reason=reason, correlation_id=audit.new_correlation_id()
            )
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001  (the audit write failed: no file leaves)
            logger.error("The emergency sheet audit failed (%s); no file was released.", type(exc).__name__)
            raise ApiError(
                ErrorCode.SERVER_ERROR,
                "The download could not be recorded, so no file was produced. Please try again.",
                status=503,
            ) from None
        response = HttpResponse(built.content, content_type=warden_export.CONTENT_TYPE)
        response["Content-Disposition"] = f'attachment; filename="{built.filename}"'
        response["Content-Length"] = str(len(built.content))
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
