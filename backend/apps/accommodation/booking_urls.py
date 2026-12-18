"""The paid booking routes (4.13a). PR #4's hostel request routes live in `urls.py` and share no path."""

from django.urls import path

from . import booking_admin_views as admin
from . import booking_views as participant
from . import cash_views, emergency_views, export_views

REF = "<str:ref>"

urlpatterns = [
    path("accommodation/config", participant.ConfigView.as_view(), name="accommodation-config"),
    path("accommodation/preference", participant.PreferenceView.as_view(), name="accommodation-preference"),
    path("accommodation/me", participant.MyAccommodationView.as_view(), name="accommodation-me"),
    path(
        "accommodation/applications",
        participant.ApplicationsView.as_view(),
        name="accommodation-applications",
    ),
    path(
        f"accommodation/applications/{REF}",
        participant.ApplicationDetailView.as_view(),
        name="accommodation-application",
    ),
    path(
        f"accommodation/applications/{REF}/welfare/mine",
        participant.MyWelfareView.as_view(),
        name="accommodation-welfare-mine",
    ),
    path("admin/accommodation/cash", cash_views.CashListView.as_view(), name="admin-accommodation-cash"),
    path(
        f"admin/accommodation/applications/{REF}/cash",
        cash_views.ApplicationCashView.as_view(),
        name="admin-accommodation-application-cash",
    ),
    path(
        "admin/accommodation/cash/<str:ref>/collected",
        cash_views.CollectedView.as_view(),
        name="admin-accommodation-cash-collected",
    ),
    path(
        "admin/accommodation/cash/<str:ref>/cancel",
        cash_views.CancelView.as_view(),
        name="admin-accommodation-cash-cancel",
    ),
    path("admin/accommodation/settings", admin.SettingsView.as_view(), name="admin-accommodation-settings"),
    path(
        "admin/accommodation/gender-options",
        admin.OptionsView.as_view(),
        name="admin-accommodation-gender-options",
    ),
    path(
        "admin/accommodation/gender-options/<str:code>",
        admin.OptionView.as_view(),
        name="admin-accommodation-gender-option",
    ),
    path(
        "admin/accommodation/applications",
        admin.ApplicationsListView.as_view(),
        name="admin-accommodation-applications",
    ),
    path(
        f"admin/accommodation/applications/{REF}",
        admin.ApplicationDetailView.as_view(),
        name="admin-accommodation-application",
    ),
    path(
        f"admin/accommodation/applications/{REF}/confirm",
        admin.ConfirmView.as_view(),
        name="admin-accommodation-application-confirm",
    ),
    path(
        f"admin/accommodation/applications/{REF}/reject",
        admin.RejectView.as_view(),
        name="admin-accommodation-application-reject",
    ),
    path(
        f"admin/accommodation/applications/{REF}/welfare",
        admin.WelfareView.as_view(),
        name="admin-accommodation-application-welfare",
    ),
    path(
        "admin/accommodation/welfare/lookup",
        admin.WelfareLookupView.as_view(),
        name="admin-accommodation-welfare-lookup",
    ),
    path(
        "admin/accommodation/welfare/disclosures",
        admin.WelfareDisclosureView.as_view(),
        name="admin-accommodation-welfare-disclosures",
    ),
    path(
        "admin/accommodation/emergency-sheet",
        emergency_views.EmergencySheetView.as_view(),
        name="admin-accommodation-emergency-sheet",
    ),
    path(
        "admin/accommodation/exports",
        export_views.ExportView.as_view(),
        name="admin-accommodation-exports",
    ),
    path(
        "admin/accommodation/complete",
        export_views.CompleteFestivalView.as_view(),
        name="admin-accommodation-complete",
    ),
    path(
        "admin/accommodation/participants/<int:account_id>/gender",
        admin.GenderCorrectionView.as_view(),
        name="admin-accommodation-participant-gender",
    ),
]
