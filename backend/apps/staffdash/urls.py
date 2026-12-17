"""`GET /api/admin/staff-dashboard` (4.14d, C-1). Its own capability, never VIEW_ANALYTICS."""

from django.urls import path

from . import views

urlpatterns = [
    path("admin/staff-dashboard", views.StaffDashboardView.as_view(), name="admin-staff-dashboard"),
]
