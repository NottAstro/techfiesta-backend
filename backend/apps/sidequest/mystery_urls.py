"""Mystery Quest HTTP routes (slice 4.8e; SRS §7.10, §15.4a)."""

from django.urls import path

from . import mystery_views as mv

urlpatterns = [
    path(
        "admin/sidequest/mystery/levels",
        mv.MysteryLevelsView.as_view(),
        name="admin-sidequest-mystery-levels",
    ),
    path(
        "admin/sidequest/mystery/levels/<int:pk>",
        mv.MysteryLevelDetailView.as_view(),
        name="admin-sidequest-mystery-level",
    ),
    path(
        "admin/sidequest/mystery",
        mv.MysteryConfigListView.as_view(),
        name="admin-sidequest-mystery-list",
    ),
    path(
        "admin/sidequest/mystery/<str:ref>/submit",
        mv.MysteryConfigSubmitView.as_view(),
        name="admin-sidequest-mystery-submit",
    ),
    path(
        "admin/sidequest/mystery/<str:ref>/approve",
        mv.MysteryConfigApproveView.as_view(),
        name="admin-sidequest-mystery-approve",
    ),
    path(
        "admin/sidequest/mystery/<str:ref>/reject",
        mv.MysteryConfigRejectView.as_view(),
        name="admin-sidequest-mystery-reject",
    ),
    path(
        "admin/sidequest/mystery/<str:ref>/activate",
        mv.MysteryConfigActivateView.as_view(),
        name="admin-sidequest-mystery-activate",
    ),
    path(
        "admin/sidequest/mystery/<str:ref>/retire",
        mv.MysteryConfigRetireView.as_view(),
        name="admin-sidequest-mystery-retire",
    ),
    path(
        "admin/sidequest/mystery/<str:ref>",
        mv.MysteryConfigDetailView.as_view(),
        name="admin-sidequest-mystery-detail",
    ),
    path(
        "staff/sidequest/mystery/verify",
        mv.MysteryVerifyView.as_view(),
        name="staff-sidequest-mystery-verify",
    ),
    path(
        "staff/sidequest/mystery/<str:ref>/import",
        mv.MysteryImportView.as_view(),
        name="staff-sidequest-mystery-import",
    ),
    path(
        "sidequest/mystery/today",
        mv.MysteryTodayView.as_view(),
        name="sidequest-mystery-today",
    ),
    path(
        "sidequest/mystery/answer",
        mv.MysteryAnswerView.as_view(),
        name="sidequest-mystery-answer",
    ),
    path(
        "sidequest/mystery/photo",
        mv.MysteryPhotoView.as_view(),
        name="sidequest-mystery-photo",
    ),
]
