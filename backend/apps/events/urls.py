"""Events routes (slice 4.3, plan §6.1). All are non-public: 401 when anonymous, not in the gate lists."""

from django.urls import path

from . import views

urlpatterns = [
    path("admin/exhibits", views.ExhibitListView.as_view(), name="admin-exhibits"),
    path("admin/exhibits/<int:pk>", views.ExhibitDetailView.as_view(), name="admin-exhibit"),
    path("admin/exhibits/<int:pk>/archive", views.ExhibitArchiveView.as_view(), name="admin-exhibit-archive"),
    path("admin/exhibits/<int:pk>/restore", views.ExhibitRestoreView.as_view(), name="admin-exhibit-restore"),
    path("admin/events", views.EventListView.as_view(), name="admin-events"),
    path("admin/events/<int:pk>", views.EventDetailView.as_view(), name="admin-event"),
    path("admin/events/<int:pk>/schedule", views.EventScheduleView.as_view(), name="admin-event-schedule"),
    path(
        "admin/events/<int:pk>/transition", views.EventTransitionView.as_view(), name="admin-event-transition"
    ),
    path("admin/events/<int:pk>/archive", views.EventArchiveView.as_view(), name="admin-event-archive"),
    path("admin/events/<int:pk>/restore", views.EventRestoreView.as_view(), name="admin-event-restore"),
    path("admin/events/<int:pk>/blockers", views.EventBlockersView.as_view(), name="admin-event-blockers"),
    path("admin/events/<int:pk>/staff", views.EventStaffView.as_view(), name="admin-event-staff"),
    path(
        "admin/events/<int:pk>/staff/<int:assignment_id>/remove",
        views.EventStaffRemoveView.as_view(),
        name="admin-event-staff-remove",
    ),
]
