"""Payment routes (4.5): initiation, detail, and the gateway webhook."""

from django.urls import path

from . import views

urlpatterns = [
    path("payments/initiate", views.InitiateView.as_view(), name="payments-initiate"),
    path("payments/<str:ref>", views.DetailView.as_view(), name="payments-detail"),
    path("webhooks/payment", views.WebhookView.as_view(), name="payments-webhook"),
]
