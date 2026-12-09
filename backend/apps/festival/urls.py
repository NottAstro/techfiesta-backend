from django.urls import path

from . import views

urlpatterns = [
    path("admin/config", views.AdminConfigView.as_view(), name="admin-config"),
]
