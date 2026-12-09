from django.urls import path

from . import views

urlpatterns = [
    path("admin/config", views.AdminConfigView.as_view(), name="admin-config"),
    path(
        "fest", views.FestView.as_view(), name="public-fest"
    ),  # public (SRS 15.3); SD-103 O-1 via PUBLIC_CONTENT_VIEWS
    path("admin/campuses", views.CampusListView.as_view(), name="admin-campuses"),
    path("admin/campuses/<int:pk>", views.CampusDetailView.as_view(), name="admin-campus"),
    path("admin/event-categories", views.EventCategoryListView.as_view(), name="admin-event-categories"),
    path(
        "admin/event-categories/<int:pk>",
        views.EventCategoryDetailView.as_view(),
        name="admin-event-category",
    ),
]
