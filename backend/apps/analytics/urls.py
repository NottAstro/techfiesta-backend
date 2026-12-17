"""Analytics routes (plan A.3): eleven names, GET only, Admin only (VIEW_ANALYTICS)."""

from django.urls import path

from . import views

urlpatterns = [
    path(
        "admin/analytics/dashboard/<str:group>",
        views.DashboardGroupView.as_view(),
        name="admin-analytics-dashboard",
    ),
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
    path(
        "admin/analytics/redemptions",
        views.RedemptionRecordsView.as_view(),
        name="admin-analytics-redemptions",
    ),
    path(
        "admin/analytics/issued-coins",
        views.IssuedCoinRecordsView.as_view(),
        name="admin-analytics-issued-coins",
    ),
    path(
        "admin/analytics/records/<str:dataset>",
        views.DatasetRecordsView.as_view(),
        name="admin-analytics-records",
    ),
]
