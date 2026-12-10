"""Participant coin routes (4.4a)."""

from django.urls import path

from . import views

urlpatterns = [
    path("coins/balance", views.BalanceView.as_view(), name="coins-balance"),
    path("coins/history", views.HistoryView.as_view(), name="coins-history"),
]
