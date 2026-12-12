"""Email template and email log routes (4.7a plan §6)."""

from django.urls import path

from . import views

urlpatterns = [
    path("admin/email-templates", views.TemplateListView.as_view(), name="admin-email-templates"),
    path("admin/email-templates/<str:key>", views.TemplateDetailView.as_view(), name="admin-email-template"),
    path(
        "admin/email-templates/<str:key>/reset",
        views.TemplateResetView.as_view(),
        name="admin-email-template-reset",
    ),
    path(
        "admin/email-templates/<str:key>/preview",
        views.TemplatePreviewView.as_view(),
        name="admin-email-template-preview",
    ),
    path(
        "admin/email-templates/<str:key>/versions",
        views.TemplateVersionsView.as_view(),
        name="admin-email-template-versions",
    ),
    path("admin/email-log", views.EmailLogView.as_view(), name="admin-email-log"),
    # 4.7b1 AN-15: the participant's own preferences.
    path("notifications/preferences", views.PreferencesView.as_view(), name="notification-preferences"),
]
