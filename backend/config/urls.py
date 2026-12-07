"""Root URL configuration. Every API route lives under /api (FR-API-1); errors keep the JSON envelope."""

from django.urls import include, path, re_path

from apps.core import views as core_views

urlpatterns = [
    path("api/", include("apps.core.urls")),
    # Keep last: every unrouted /api/* path gets the NOT_FOUND envelope, whether DEBUG is on or off.
    re_path(r"^api/", core_views.unknown_api_path, name="api-not-found"),
]

handler400 = "apps.core.views.bad_request"
handler404 = "apps.core.views.not_found"
handler500 = "apps.core.views.server_error"
