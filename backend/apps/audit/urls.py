"""Audit reading routes (Task 13)."""

from django.urls import path

from . import views

urlpatterns = [
    path("audit/mine", views.OwnHistoryView.as_view(), name="audit-mine"),
    path("admin/audit", views.AuditListView.as_view(), name="admin-audit"),
    path("admin/audit/export", views.AuditExportView.as_view(), name="admin-audit-export"),
]
