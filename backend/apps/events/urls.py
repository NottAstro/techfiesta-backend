"""Events routes. The `admin/...` routes (slice 4.3, plan §6.1) are non-public: 401 when anonymous, not in the
gate lists. The three public reads (slice 4.2b, EF-1) are GET only and listed in `PUBLIC_CONTENT_VIEWS`."""

from django.urls import path

from . import views

urlpatterns = [
    # Public (anonymous, GET and HEAD).
    path("events", views.PublicEventListView.as_view(), name="public-events"),
    path("events/<slug:slug>", views.PublicEventDetailView.as_view(), name="public-event"),
    path("schedule", views.PublicScheduleView.as_view(), name="public-schedule"),
    # Admin.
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
    # 4.6d1 (ED-10, RL-3): the cancellation marker (with its dry run) and its progress read; Admin only.
    path("admin/events/<int:pk>/cancel", views.EventCancelView.as_view(), name="admin-event-cancel"),
    path(
        "admin/events/<int:pk>/cancellation",
        views.EventCancellationView.as_view(),
        name="admin-event-cancellation",
    ),
    path("admin/events/<int:pk>/staff", views.EventStaffView.as_view(), name="admin-event-staff"),
    path(
        "admin/events/<int:pk>/staff/<int:assignment_id>/remove",
        views.EventStaffRemoveView.as_view(),
        name="admin-event-staff-remove",
    ),
]
