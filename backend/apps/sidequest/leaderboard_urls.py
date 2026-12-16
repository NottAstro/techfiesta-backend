"""SideQuest leaderboard and day settlement URL routes (slice 4.8d)."""

from django.urls import path

from . import leaderboard_views as lv

urlpatterns = [
    path("sidequest/leaderboard", lv.ParticipantLeaderboardView.as_view(), name="sidequest-leaderboard"),
    path(
        "staff/sidequest/leaderboards",
        lv.StaffLeaderboardView.as_view(),
        name="staff-sidequest-leaderboards",
    ),
    path(
        "admin/sidequest/leaderboards/config",
        lv.LeaderboardConfigListView.as_view(),
        name="admin-sidequest-leaderboards-config",
    ),
    path(
        "admin/sidequest/leaderboards/config/save",
        lv.LeaderboardConfigUpdateView.as_view(),
        name="admin-sidequest-leaderboards-config-save",
    ),
    path(
        "staff/sidequest/days/<int:day>/settlement",
        lv.DaySettlementPreviewView.as_view(),
        name="staff-sidequest-day-settlement",
    ),
    path(
        "staff/sidequest/days/<int:day>/settle",
        lv.DaySettlementSettleView.as_view(),
        name="staff-sidequest-day-settle",
    ),
    path(
        "staff/sidequest/days/<int:day>/amendments",
        lv.DayAmendmentsView.as_view(),
        name="staff-sidequest-day-amendments",
    ),
]
