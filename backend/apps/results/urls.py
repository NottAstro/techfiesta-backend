"""Results routes (plan 4.6f section 6; SRS 15.4a `POST /api/admin/events/:id/results`, `.../finalize`).
Admin Portal only: there is no participant or public results route (RF-20)."""

from django.urls import path

from . import views

urlpatterns = [
    path("admin/events/<int:event_id>/results", views.ResultsView.as_view(), name="admin-event-results"),
    path(
        "admin/events/<int:event_id>/results/candidates",
        views.CandidatesView.as_view(),
        name="admin-event-result-candidates",
    ),
    path("admin/events/<int:event_id>/finalize", views.FinaliseView.as_view(), name="admin-event-finalize"),
    path(
        "admin/events/<int:event_id>/unfinalize",
        views.UnfinaliseView.as_view(),
        name="admin-event-unfinalize",
    ),
    path("admin/events/<int:event_id>/settle", views.SettleView.as_view(), name="admin-event-settle"),
    path("admin/events/<int:event_id>/unsettle", views.UnsettleView.as_view(), name="admin-event-unsettle"),
]
