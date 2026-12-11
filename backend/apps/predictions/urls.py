"""Prediction routes (slice 4.10). All non-public: 401 when anonymous (plan section 6)."""

from django.urls import path

from . import views

urlpatterns = [
    path("predictions/markets", views.MarketListView.as_view(), name="predictions-markets"),
    path("predictions/markets/<str:ref>/stake", views.StakeView.as_view(), name="predictions-stake"),
    path("predictions/mine", views.MineView.as_view(), name="predictions-mine"),
    path("admin/predictions/markets", views.AdminMarketListView.as_view(), name="admin-predictions-markets"),
    path(
        "admin/predictions/markets/<str:ref>",
        views.AdminMarketDetailView.as_view(),
        name="admin-predictions-market",
    ),
    path(
        "admin/predictions/markets/<str:ref>/open",
        views.AdminMarketOpenView.as_view(),
        name="admin-predictions-market-open",
    ),
    path(
        "admin/predictions/markets/<str:ref>/close",
        views.AdminMarketCloseView.as_view(),
        name="admin-predictions-market-close",
    ),
    path(
        "admin/predictions/markets/<str:ref>/settle",
        views.AdminMarketSettleView.as_view(),
        name="admin-predictions-market-settle",
    ),
    path(
        "admin/predictions/markets/<str:ref>/void",
        views.AdminMarketVoidView.as_view(),
        name="admin-predictions-market-void",
    ),
]
