"""`POST /api/admin/event-exports/<ref>` and `.../<ref>/download` (FR-ANL-23; C-2). Event Coordinators only,
each for an assigned event. POSTs: they write audit rows and move personal data out, so CSRF applies, nothing
is prefetched and the token travels in no URL."""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.analytics.limits import AnalyticsLimiter
from apps.audit import service as audit
from apps.core.responses import ok

from . import validation
from .exports import event_roster
from .views import NoStore

CanExportEventRoster = requires(
    Capability.EXPORT_EVENT_ROSTER, "Only an Event Coordinator exports an event's registrations."
)


class RosterView(NoStore, APIView):
    permission_classes = [IsAuthenticated, CanExportEventRoster]

    def check_throttles(self, request):
        """After the permission check: one unit per request of the account's read allowance."""
        AnalyticsLimiter().consume(request.user.pk).enforce()

    def perform_content_negotiation(self, request, force=False):
        # The Accept header is ignored: a 406 would leave the JSON envelope; errors stay JSON.
        return JSONRenderer(), JSONRenderer.media_type


class PrepareView(RosterView):
    def post(self, request, ref: str):
        validation.body_of(request, frozenset())
        export = event_roster.prepare(
            ref, actor_id=request.user.pk, source_address=audit.client_address(request)
        )
        return ok({"export": export}, status=201)


class DownloadView(RosterView):
    def post(self, request, ref: str):
        data = validation.body_of(request, frozenset({"token"}))
        built = event_roster.download(
            ref,
            data.get("token"),
            actor_id=request.user.pk,
            source_address=audit.client_address(request),
        )
        response = HttpResponse(built.content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{built.filename}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response
