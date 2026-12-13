"""SideQuest lab routes (4.8a; SRS section 15.4a). Admin configuration under `/api/admin/sidequest/`, the
lab desk
under `/api/staff/sidequest/`. References are plain `str` segments checked by the view (a malformed one is
404)."""

from django.urls import path

from . import views, views_results

urlpatterns = [
    path("admin/sidequest/settings", views.SettingsView.as_view(), name="admin-sidequest-settings"),
    path("admin/sidequest/activities", views.ActivitiesView.as_view(), name="admin-sidequest-activities"),
    path(
        "admin/sidequest/activities/<int:pk>", views.ActivityView.as_view(), name="admin-sidequest-activity"
    ),
    path("admin/sidequest/tiers", views.TiersView.as_view(), name="admin-sidequest-tiers"),
    path("admin/sidequest/tiers/<int:pk>", views.TierView.as_view(), name="admin-sidequest-tier"),
    path("admin/sidequest/terminals", views.TerminalsView.as_view(), name="admin-sidequest-terminals"),
    path("admin/sidequest/terminals/<int:pk>", views.TerminalView.as_view(), name="admin-sidequest-terminal"),
    path("admin/sidequest/windows", views.WindowsView.as_view(), name="admin-sidequest-windows"),
    path("admin/sidequest/windows/<int:day>", views.WindowView.as_view(), name="admin-sidequest-window"),
    path("admin/sidequest/limits", views.LimitsView.as_view(), name="admin-sidequest-limits"),
    path(
        "admin/sidequest/limits/<int:pk>/approve",
        views.LimitDecisionView.as_view(),
        name="admin-sidequest-limit-approve",
    ),
    path(
        "admin/sidequest/limits/<int:pk>/reject",
        views.LimitRejectView.as_view(),
        name="admin-sidequest-limit-reject",
    ),
    path("admin/sidequest/overrides", views.OverridesView.as_view(), name="admin-sidequest-overrides"),
    path(
        "admin/sidequest/overrides/<int:pk>/approve",
        views.OverrideDecisionView.as_view(),
        name="admin-sidequest-override-approve",
    ),
    path(
        "admin/sidequest/overrides/<int:pk>/reject",
        views.OverrideRejectView.as_view(),
        name="admin-sidequest-override-reject",
    ),
    path("admin/sidequest/handles/<str:uid>", views.HandleView.as_view(), name="admin-sidequest-handle"),
    path("staff/sidequest/sessions", views.SessionsView.as_view(), name="staff-sidequest-sessions"),
    path(
        "staff/sidequest/sessions/<str:ref>/close",
        views.SessionCloseView.as_view(),
        name="staff-sidequest-session-close",
    ),
    path("staff/sidequest/sessions/<str:ref>/board", views.BoardView.as_view(), name="staff-sidequest-board"),
    path("staff/sidequest/lookup", views.LookupView.as_view(), name="staff-sidequest-lookup"),
    path("staff/sidequest/checkin", views.CheckinView.as_view(), name="staff-sidequest-checkin"),
    path("staff/sidequest/attempts", views.AttemptsView.as_view(), name="staff-sidequest-attempts"),
    path(
        "staff/sidequest/attempts/retrospective",
        views.RetrospectiveView.as_view(),
        name="staff-sidequest-retrospective",
    ),
    path(
        "staff/sidequest/attempts/<str:ref>/finish",
        views.AttemptFinishView.as_view(),
        name="staff-sidequest-attempt-finish",
    ),
    # 4.8b: result import (plan B.3). `unmatched` is listed before the `<ref>` route.
    path(
        "staff/sidequest/results/import",
        views_results.ImportView.as_view(),
        name="staff-sidequest-results-import",
    ),
    path(
        "staff/sidequest/results/unmatched",
        views_results.UnmatchedView.as_view(),
        name="staff-sidequest-results-unmatched",
    ),
    path("staff/sidequest/results", views_results.ResultsView.as_view(), name="staff-sidequest-results"),
    path(
        "staff/sidequest/results/rows/<int:pk>/bind",
        views_results.BindView.as_view(),
        name="staff-sidequest-result-row-bind",
    ),
    path(
        "staff/sidequest/results/<str:ref>",
        views_results.ResultView.as_view(),
        name="staff-sidequest-result",
    ),
    path(
        "staff/sidequest/results/<str:ref>/download",
        views_results.DownloadView.as_view(),
        name="staff-sidequest-result-download",
    ),
]
