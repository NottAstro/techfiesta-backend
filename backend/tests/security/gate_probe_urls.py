"""TEST-ONLY URLconf for the security-state gate (Phase 2 Task 3, T3-D). Never imported by the app.

The real URLconf, plus probes for every route class the gate must handle. The real auth endpoints that carry
the allowlisted names arrive in Tasks 7 and 9; until then probes stand under those exact names.
"""

from __future__ import annotations

from django.http import JsonResponse
from django.urls import URLPattern, URLResolver, include, path
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from config.urls import handler400, handler404, handler500  # noqa: F401  (the real error handlers)
from tests.accounts.session_probe_urls import sign_in

ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]


@api_view(ALL_METHODS)
def probe(request):
    """A DRF view with no annotation: only the global defaults and the gate protect it."""
    return Response({"ok": True, "account": request.user.pk})


@api_view(["GET", "HEAD"])
def read_only_probe(request):
    """A read-only, account-scoped view (FR-RBAC-14o: every read-only endpoint returning account data)."""
    return Response({"ok": True, "account": request.user.pk})


@api_view(ALL_METHODS)
@authentication_classes([])
@permission_classes([AllowAny])
def public_probe(request):
    """An annotated public view, like the health check: a restricted session is still refused here (I-4)."""
    return Response({"ok": True})


def plain_django_probe(request):
    """A plain Django view, not DRF: the gate protects it too."""
    return JsonResponse({"ok": True})


ALLOWLISTED_NAMES = (
    "auth-me",
    "auth-logout",
    "auth-password-change",
    "auth-password-reset-request",
    "auth-password-reset-verify",
    "auth-password-reset-complete",
    "auth-password-setup",
    "auth-profile",
)

namespaced = ([path("me", probe, name="auth-me")], "namespaced")


def _real_routes_without(patterns, names: frozenset[str]) -> list:
    """The real URLconf minus routes whose names a probe above stands in for (Task 7 made `auth-me` and
    `auth-logout` real): each allowlisted name must belong to exactly one route in this URLconf."""
    kept = []
    for entry in patterns:
        if isinstance(entry, URLResolver):
            inner = _real_routes_without(entry.url_patterns, names)
            kept.append(
                URLResolver(entry.pattern, inner, entry.default_kwargs, entry.app_name, entry.namespace)
            )
        elif isinstance(entry, URLPattern) and entry.name not in names:
            kept.append(entry)
    return kept


_real = __import__("config.urls", fromlist=["urlpatterns"]).urlpatterns

urlpatterns = [
    path("probe/sign-in", sign_in),
    # Stand-ins for the allowlisted endpoints (Tasks 7 and 9), under their exact names.
    *[path(f"probe/{name}", probe, name=name) for name in ALLOWLISTED_NAMES],
    # Every other route class (FR-RBAC-14o).
    path("probe/participant/team", probe, name="probe-participant"),
    path("probe/staff/checkin", probe, name="probe-staff"),
    path("probe/admin/config", probe, name="probe-admin"),
    path("probe/me/history", read_only_probe, name="probe-read-only"),
    path("probe/unannotated", probe),  # no name, no annotation: AT-ACC-49
    path("probe/public", public_probe, name="probe-public"),
    path("probe/plain", plain_django_probe, name="probe-plain"),
    # Alternate routes to an allowlisted view: another name, a prefix-alike name, a namespace.
    path("probe/alias-of-me", probe, name="auth-me-alias"),
    path("probe/auth-me/extra", probe, name="auth-me/extra"),
    path("probe/ns/", include(namespaced)),
    path("", include(_real_routes_without(_real, frozenset(ALLOWLISTED_NAMES)))),
]
