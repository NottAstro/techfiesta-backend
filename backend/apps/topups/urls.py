"""Top-up routes (4.11a): terms, initiation and detail. Payment starts through the payments routes."""

from django.urls import path

from . import views

urlpatterns = [
    path("topups/terms", views.TermsView.as_view(), name="topups-terms"),
    path("topups/initiate", views.InitiateView.as_view(), name="topups-initiate"),
    path("topups/<str:ref>", views.DetailView.as_view(), name="topups-detail"),
]
