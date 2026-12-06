"""Root URL configuration. Every API route lives under /api (FR-API-1); errors keep the JSON envelope."""

from django.urls import include, path

urlpatterns = [
    path("api/", include("apps.core.urls")),
]

handler404 = "apps.core.views.not_found"
handler500 = "apps.core.views.server_error"
