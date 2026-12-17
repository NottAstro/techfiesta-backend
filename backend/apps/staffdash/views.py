"""`GET /api/admin/staff-dashboard` (FR-ANL-1; C-1): the caller's own scoped figures, and nothing else.

A capability of its own, never `VIEW_ANALYTICS` (which stays Admin only). No parameter chooses the role, event
or stall: the account does."""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated

from apps.access.capabilities import CAPABILITY_ROLES, Capability
from apps.access.permissions import requires
from apps.accounts.services.actors import current_actor
from apps.analytics.reports import common
from apps.analytics.views import AnalyticsView
from apps.core.responses import ok

from . import dashboard

CanViewScopedDashboard = requires(
    Capability.VIEW_SCOPED_DASHBOARD, "There is no scoped dashboard for your role."
)


class StaffDashboardView(AnalyticsView):
    """`AnalyticsView` supplies the per-account limit and `Cache-Control: no-store`."""

    permission_classes = [IsAuthenticated, CanViewScopedDashboard]

    def get(self, request):
        with common.snapshot() as snap:
            actor = current_actor(request.user.pk, roles=CAPABILITY_ROLES[Capability.VIEW_SCOPED_DASHBOARD])
            report = dashboard.BUILDERS[actor.role](actor, snap)
        return ok({"role": actor.role, "computed_at": snap.iso(), **report})
