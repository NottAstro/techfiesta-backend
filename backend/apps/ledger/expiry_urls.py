"""Admin coin-expiry routes (4.11b plan section 4): non-public, behind `MANAGE_COIN_EXPIRY` (Admin only)."""

from django.urls import path

from . import expiry_views as views

urlpatterns = [
    path(
        "admin/coins/expiry/cohorts", views.CohortListCreateView.as_view(), name="admin-coin-expiry-cohorts"
    ),
    path(
        "admin/coins/expiry/cohorts/<str:ref>/dry-run",
        views.CohortDryRunView.as_view(),
        name="admin-coin-expiry-dry-run",
    ),
    path(
        "admin/coins/expiry/cohorts/<str:ref>/apply",
        views.CohortApplyView.as_view(),
        name="admin-coin-expiry-apply",
    ),
    path("admin/coins/expiry/runs", views.RunListView.as_view(), name="admin-coin-expiry-runs"),
    path("admin/coins/expiry/runs/<str:ref>", views.RunView.as_view(), name="admin-coin-expiry-run"),
]
