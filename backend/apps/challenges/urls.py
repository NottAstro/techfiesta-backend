"""Challenge pool routes (slice 4.9a; SRS §15.4a keeps the paths under `admin/sidequest/pools`) and the
participant routes (slice 4.9b; SRS §15.4.3)."""

from django.urls import path

from . import participant_views, staff_views, views

BASE = "admin/sidequest/pools"
STAFF = "staff/challenges/assignments"

urlpatterns = [
    path(BASE, views.PoolListView.as_view(), name="admin-challenge-pools"),
    path(f"{BASE}/<str:ref>", views.PoolDetailView.as_view(), name="admin-challenge-pool"),
    path(
        f"{BASE}/<str:ref>/definitions",
        views.DefinitionListView.as_view(),
        name="admin-challenge-definitions",
    ),
    path(
        f"{BASE}/<str:ref>/definitions/<str:definition_ref>",
        views.DefinitionDetailView.as_view(),
        name="admin-challenge-definition",
    ),
    path(f"{BASE}/<str:ref>/apply-fee", views.ApplyFeeView.as_view(), name="admin-challenge-pool-fee"),
    path(f"{BASE}/<str:ref>/submit", views.SubmitView.as_view(), name="admin-challenge-pool-submit"),
    path(f"{BASE}/<str:ref>/approve", views.ApproveView.as_view(), name="admin-challenge-pool-approve"),
    path(f"{BASE}/<str:ref>/reject", views.RejectView.as_view(), name="admin-challenge-pool-reject"),
    path(f"{BASE}/<str:ref>/activate", views.ActivateView.as_view(), name="admin-challenge-pool-activate"),
    path(f"{BASE}/<str:ref>/retire", views.RetireView.as_view(), name="admin-challenge-pool-retire"),
    path("challenges/current", participant_views.CurrentView.as_view(), name="challenge-current"),
    path("challenges/<str:ref>/accept", participant_views.AcceptView.as_view(), name="challenge-accept"),
    path("challenges/<str:ref>/reject", participant_views.RejectView.as_view(), name="challenge-reject"),
    path(
        "challenges/<str:ref>/evidence", participant_views.EvidenceView.as_view(), name="challenge-evidence"
    ),
    path(STAFF, staff_views.AssignmentListView.as_view(), name="staff-challenge-assignments"),
    path(
        f"{STAFF}/<str:ref>",
        staff_views.AssignmentDetailView.as_view(),
        name="staff-challenge-assignment",
    ),
    path(f"{STAFF}/<str:ref>/verify", staff_views.VerifyView.as_view(), name="staff-challenge-verify"),
    path(
        f"{STAFF}/<str:ref>/evidence/<str:file_ref>",
        staff_views.EvidenceView.as_view(),
        name="staff-challenge-evidence",
    ),
]
