"""Top-up routes (4.11a1 + 4.11a2): participant routes and staff exceptions views."""

from django.urls import path

from . import admin_views, views

urlpatterns = [
    path("topups/terms", views.TermsView.as_view(), name="topups-terms"),
    path("topups/initiate", views.InitiateView.as_view(), name="topups-initiate"),
    path("topups/<str:ref>", views.DetailView.as_view(), name="topups-detail"),
    path("admin/topups", admin_views.TopUpListView.as_view(), name="admin-topups"),
    path(
        "admin/topups/availability", admin_views.AvailabilityView.as_view(), name="admin-topups-availability"
    ),
    path("admin/topups/<str:ref>", admin_views.TopUpDetailView.as_view(), name="admin-topup"),
]
