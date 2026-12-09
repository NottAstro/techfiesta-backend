"""TEST-ONLY URLconf for AT-RBAC-10 / FR-RBAC-16 (Phase 2 Task 11). Never imported by the application.

The real URLconf plus one Proctor-gated probe: Proctor-gated endpoints arrive with SideQuest (Phase 4.8), so
until then the requirement is proven against this stand-in at `scope="infrastructure"` (master plan R11).
"""

from __future__ import annotations

from django.urls import include, path
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.access.models import Permission
from apps.access.permissions import granted
from config.urls import handler400, handler404, handler500  # noqa: F401  (the real error handlers)


@api_view(["GET"])
@permission_classes([IsAuthenticated, granted(Permission.PROCTOR)])
def proctor_probe(request):
    return Response({"ok": True, "account": request.user.pk})


urlpatterns = [
    path("probe/proctor", proctor_probe, name="probe-proctor"),
    path("", include("config.urls")),
]
