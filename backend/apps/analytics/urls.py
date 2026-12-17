"""Analytics routes (plan A.3): eight names, GET only, Admin only (VIEW_ANALYTICS)."""

from django.urls import path

from . import scoped_views, views

urlpatterns = [
    path(
        "admin/analytics/dashboard/<str:group>",
        views.DashboardGroupView.as_view(),
        name="admin-analytics-dashboard",
    ),
    # 4.14d (C-1): not an analytics route; its own capability, never VIEW_ANALYTICS.
    path("admin/staff-dashboard", scoped_views.StaffDashboardView.as_view(), name="admin-staff-dashboard"),
    path("admin/analytics/funnel", views.FunnelView.as_view(), name="admin-analytics-funnel"),
    path("admin/analytics/circulation", views.CirculationView.as_view(), name="admin-analytics-circulation"),
    path("admin/analytics/holds", views.HoldsView.as_view(), name="admin-analytics-holds"),
    path(
        "admin/analytics/staff-activity",
        views.StaffActivityView.as_view(),
        name="admin-analytics-staff-activity",
    ),
    path(
        "admin/analytics/coin-managers",
        views.CoinManagersView.as_view(),
        name="admin-analytics-coin-managers",
    ),
    path("admin/analytics/oversight", views.OversightView.as_view(), name="admin-analytics-oversight"),
    path("admin/analytics/indicators", views.IndicatorsView.as_view(), name="admin-analytics-indicators"),
]
