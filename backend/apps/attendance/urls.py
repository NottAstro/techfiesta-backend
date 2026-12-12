"""Check-in routes (slice 4.6e, plan section 6). `/api/staff/checkin/*` serves the desk for Admin, Coordinator
and Volunteer; the attendance read is an Admin Portal route."""

from django.urls import path

from . import views

urlpatterns = [
    path("staff/checkin/events", views.EventsView.as_view(), name="staff-checkin-events"),
    path("staff/checkin/lookup", views.LookupView.as_view(), name="staff-checkin-lookup"),
    path("staff/checkin/scan", views.ScanView.as_view(), name="staff-checkin-scan"),
    path("staff/checkin/manual", views.ManualView.as_view(), name="staff-checkin-manual"),
    path(
        "admin/events/<int:event_id>/attendance",
        views.AttendanceView.as_view(),
        name="admin-event-attendance",
    ),
]
