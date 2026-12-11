"""Hostel accommodation routes (participant and Admin)."""

from django.urls import path

from . import views

urlpatterns = [
    path("accommodation/request", views.MyRequestView.as_view(), name="accommodation-request"),
    path("admin/accommodation/requests", views.StaffListView.as_view(), name="accommodation-requests"),
    path("admin/accommodation/summary", views.StaffSummaryView.as_view(), name="accommodation-summary"),
    path(
        "admin/accommodation/requests/<int:pk>/welfare",
        views.StaffWelfareView.as_view(),
        name="accommodation-request-welfare",
    ),
    path(
        "admin/accommodation/requests/<int:pk>",
        views.StaffDecisionView.as_view(),
        name="accommodation-decision",
    ),
]
