"""TEST-ONLY URLconf for API authentication and CSRF (Phase 2 Task 3, T3-C). Never imported by the app.

It is the real URLconf plus a few probes. The real authenticated endpoints arrive with Task 7; until then
(SD-33) `probe/protected` stands in for them: a DRF view with no annotation of its own, protected only by the
project's global DRF defaults (the real authentication class, IsAuthenticated, the real exception handler).
"""

from __future__ import annotations

from django.http import JsonResponse
from django.urls import include, path
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.decorators import api_view
from rest_framework.response import Response

from config.urls import handler400, handler404, handler500  # noqa: F401  (the real error handlers)
from tests.accounts.session_probe_urls import sign_in


@api_view(["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
def protected(request):  # no annotation: the global defaults alone protect it
    return Response({"ok": True, "account": request.user.pk})


@ensure_csrf_cookie
def csrf_cookie(request):
    """Issues the CSRF cookie, as `GET /api/auth/me` will (Task 7; I-3)."""
    return JsonResponse({"ok": True})


urlpatterns = [
    path("probe/sign-in", sign_in),
    path("probe/csrf", csrf_cookie),
    path("probe/protected", protected),
    path("", include("config.urls")),
]
