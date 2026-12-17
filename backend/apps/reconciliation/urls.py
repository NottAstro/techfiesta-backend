# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""Reconciliation, close-out and export routes under `/api/admin/` (4.14b1; Admin only)."""

from django.urls import path

from . import roster_views, views

urlpatterns = [
    path("admin/reconciliation/summary", views.SummaryView.as_view(), name="admin-reconciliation-summary"),
    path("admin/reconciliation/runs", views.RunsView.as_view(), name="admin-reconciliation-runs"),
    path(
        "admin/reconciliation/runs/<str:ref>", views.RunDetailView.as_view(), name="admin-reconciliation-run"
    ),
    path("admin/reconciliation/orders", views.OrdersView.as_view(), name="admin-reconciliation-orders"),
    path(
        "admin/reconciliation/shortfalls",
        views.ShortfallsView.as_view(),
        name="admin-reconciliation-shortfalls",
    ),
    path("admin/reconciliation/vendors", views.VendorsView.as_view(), name="admin-reconciliation-vendors"),
    path(
        "admin/reconciliation/payments/<str:ref>/apply",
        views.ApplyView.as_view(),
        name="admin-reconciliation-payment-apply",
    ),
    path(
        "admin/reconciliation/acknowledgements",
        views.AcknowledgementsView.as_view(),
        name="admin-reconciliation-acknowledgements",
    ),
    path(
        "admin/reconciliation/closeout/preview",
        views.PreviewView.as_view(),
        name="admin-reconciliation-closeout-preview",
    ),
    path(
        "admin/reconciliation/closeout/close",
        views.CloseView.as_view(),
        name="admin-reconciliation-closeout-close",
    ),
    path(
        "admin/reconciliation/closeout/reopen",
        views.ReopenView.as_view(),
        name="admin-reconciliation-closeout-reopen",
    ),
    path("admin/reconciliation/closeout", views.CloseoutView.as_view(), name="admin-reconciliation-closeout"),
    path("admin/exports/<str:kind>", views.ExportView.as_view(), name="admin-exports"),
    # 4.14d (C-2, FR-ANL-23): the Event Coordinator's export of an assigned event.
    path("admin/event-exports/<str:ref>", roster_views.PrepareView.as_view(), name="admin-event-export"),
    path(
        "admin/event-exports/<str:ref>/download",
        roster_views.DownloadView.as_view(),
        name="admin-event-export-download",
    ),
]
