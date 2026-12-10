"""Permission-grant routes (Task 11). Not in the gate's allowlists: a restricted account cannot reach them."""

from django.urls import path

from . import views

urlpatterns = [
    path("admin/permissions/grant", views.GrantView.as_view(), name="admin-permission-grant"),
    path("admin/permissions/revoke", views.RevokeView.as_view(), name="admin-permission-revoke"),
    path(
        "admin/accounts/<int:account_id>/grants",
        views.AccountGrantsView.as_view(),
        name="admin-account-grants",
    ),
]
