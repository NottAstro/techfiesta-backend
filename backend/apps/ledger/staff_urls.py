"""Staff coin routes (4.4b plan section 6.1): 12 names, non-public, behind the capabilities of section 7."""

from django.urls import path

from . import staff_views as views

urlpatterns = [
    path("admin/coins/adjust", views.AdjustView.as_view(), name="admin-coins-adjust"),
    path("admin/coins/adjustments", views.AdjustmentListView.as_view(), name="admin-coins-adjustments"),
    path(
        "admin/coins/adjustments/<str:ref>/approve",
        views.AdjustmentApproveView.as_view(),
        name="admin-coins-adjustment-approve",
    ),
    path(
        "admin/coins/adjustments/<str:ref>/reject",
        views.AdjustmentRejectView.as_view(),
        name="admin-coins-adjustment-reject",
    ),
    path(
        "admin/coins/adjustments/<str:ref>/cancel",
        views.AdjustmentCancelView.as_view(),
        name="admin-coins-adjustment-cancel",
    ),
    path("admin/coins/reversals", views.ReversalListCreateView.as_view(), name="admin-coins-reversals"),
    path(
        "admin/coins/reversals/<str:ref>/approve",
        views.ReversalApproveView.as_view(),
        name="admin-coins-reversal-approve",
    ),
    path(
        "admin/coins/reversals/<str:ref>/reject",
        views.ReversalRejectView.as_view(),
        name="admin-coins-reversal-reject",
    ),
    path(
        "admin/coins/reversals/<str:ref>/cancel",
        views.ReversalCancelView.as_view(),
        name="admin-coins-reversal-cancel",
    ),
    path(
        "admin/coins/participants/<str:unique_user_id>",
        views.ParticipantView.as_view(),
        name="admin-coins-participant",
    ),
    path(
        "admin/coins/participants/<str:unique_user_id>/history",
        views.ParticipantHistoryView.as_view(),
        name="admin-coins-participant-history",
    ),
    path("admin/coins/entries/<str:transaction_id>", views.EntryView.as_view(), name="admin-coins-entry"),
]
