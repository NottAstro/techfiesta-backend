from django.urls import path

from . import views

BASE = "admin/privacy/"
RUN = BASE + "purge-runs/<str:ref>"  # an unknown or malformed ref is the service's 404

urlpatterns = [
    path(BASE + "purge/preview", views.PreviewView.as_view(), name="admin-privacy-purge-preview"),
    path(BASE + "attestations", views.AttestationsView.as_view(), name="admin-privacy-attestations"),
    path(BASE + "purge-runs", views.RunsView.as_view(), name="admin-privacy-purge-runs"),
    path(RUN, views.RunDetailView.as_view(), name="admin-privacy-purge-run"),
    path(RUN + "/export", views.ExportView.as_view(), name="admin-privacy-purge-run-export"),
    path(RUN + "/cancel", views.CancelView.as_view(), name="admin-privacy-purge-run-cancel"),
    path(RUN + "/start", views.StartView.as_view(), name="admin-privacy-purge-run-start"),
    path(RUN + "/halt", views.HaltView.as_view(), name="admin-privacy-purge-run-halt"),
    path(RUN + "/resume", views.ResumeView.as_view(), name="admin-privacy-purge-run-resume"),
    path(RUN + "/close", views.CloseView.as_view(), name="admin-privacy-purge-run-close"),
]
