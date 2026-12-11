"""The warden export route (4.13b WX-2, WX-11, WX-13, WX-16, WX-17; FR-ACM-20 to FR-ACM-25).

`POST /api/admin/accommodation/exports` with `{scope: "FULL" | "DELTA", since?, reason}`; the response IS the
.xlsx file. A POST because it writes an audit row and moves personal data out of the system: CSRF applies, a
browser never prefetches it, and no date travels in a URL or an access log.

Order of events: capability (Admin only, `MANAGE_ACCOMMODATION`), parse and bound the body, build the workbook
from one snapshot, commit the audit row (and the other Admin's notice), and only then return the bytes. If
the audit write fails the answer is 503 and no file leaves. Errors stay JSON.

There is no GET route, no export by email or link and no stored copy, and no warden account, role or access
of any kind exists or is created here (ED-35).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.errors import ApiError, ErrorCode

from . import validation, warden_export
from .errors import invalid

logger = logging.getLogger("apps.accommodation")

CanManage = requires(Capability.MANAGE_ACCOMMODATION, "Only an Admin manages accommodation.")
EXPORT_KEYS = frozenset({"scope", "since", "reason"})
MAX_SINCE_LENGTH = 40


def _since(scope: str, data: dict) -> datetime | None:
    raw = data.get("since")
    if scope == warden_export.FULL:
        if raw is not None:
            raise invalid("since", "A full export has no date.")
        return None
    if not isinstance(raw, str) or not raw or len(raw) > MAX_SINCE_LENGTH or not raw.isascii():
        raise invalid("since", "Send the date and time as ISO 8601 with its offset.")
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise invalid("since", "Send the date and time as ISO 8601 with its offset.") from None
    if value.tzinfo is None or value.utcoffset() is None:
        raise invalid("since", "The date and time need an offset, for example +05:30.")
    now = timezone.now()
    if value > now or value < now - timedelta(days=warden_export.MAX_LOOKBACK_DAYS):
        raise invalid("since", "Choose a time in the last 365 days, not in the future.")
    return value


def _reason(raw: object) -> str:
    value = validation.note(raw, field="reason", required=True, high=500)
    if len(value) < 5:
        raise invalid("reason", "Give a reason of at least 5 characters.")
    return value


class ExportView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def perform_content_negotiation(self, request, force=False):
        # The Accept header is ignored: a 406 would leave the JSON envelope; errors stay JSON.
        return JSONRenderer(), JSONRenderer.media_type

    def post(self, request):
        data = validation.body_of(request, EXPORT_KEYS)
        scope = data.get("scope")
        if not isinstance(scope, str) or scope not in warden_export.SCOPES:
            raise invalid("scope", "Choose FULL or DELTA.")
        since = _since(scope, data)
        reason = _reason(data.get("reason"))

        built = warden_export.build(scope=scope, since=since)
        try:
            warden_export.record_release(
                built, actor=request.user, reason=reason, correlation_id=audit.new_correlation_id()
            )
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001  (the audit write failed: no file leaves, WX-11)
            logger.error(
                "The warden export audit write failed (%s); no file was released.", type(exc).__name__
            )
            raise ApiError(
                ErrorCode.SERVER_ERROR,
                "The export could not be recorded, so no file was produced. Please try again.",
                status=503,
            ) from None
        response = HttpResponse(built.content, content_type=warden_export.CONTENT_TYPE)
        response["Content-Disposition"] = f'attachment; filename="{built.filename}"'
        response["Content-Length"] = str(len(built.content))
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
