"""Authentication routes (SRS §15.2). The names `auth-me` and `auth-logout` are in the gate's allowlists
(FR-RBAC-14p, OD-12): renaming them would lock restricted accounts out of these routes."""

from django.urls import path

from . import views

urlpatterns = [
    path("auth/me", views.MeView.as_view(), name="auth-me"),
    path("auth/profile", views.ProfileView.as_view(), name="auth-profile"),
    path("auth/login", views.LoginView.as_view(), name="auth-login"),
    path("auth/logout", views.LogoutView.as_view(), name="auth-logout"),
    path("auth/signup/nmims", views.SignupNmimsView.as_view(), name="auth-signup-nmims"),
    path("auth/otp/verify", views.OtpVerifyView.as_view(), name="auth-otp-verify"),
    path("auth/otp/resend", views.OtpResendView.as_view(), name="auth-otp-resend"),
    path("auth/signup/external", views.SignupExternalView.as_view(), name="auth-signup-external"),
    # Passwords (Task 9). The first four names are in the security-state allowlist (FR-RBAC-14p); all five are
    # in the account-state allowlist (SD-26). Renaming them would lock restricted accounts out.
    path("auth/password/change", views.PasswordChangeView.as_view(), name="auth-password-change"),
    path("auth/password/reset/request", views.ResetRequestView.as_view(), name="auth-password-reset-request"),
    path("auth/password/reset/verify", views.ResetVerifyView.as_view(), name="auth-password-reset-verify"),
    path(
        "auth/password/reset/complete", views.ResetCompleteView.as_view(), name="auth-password-reset-complete"
    ),
    path("auth/password/setup", views.PasswordSetupView.as_view(), name="auth-password-setup"),
    # Admin and Event Coordinator: staff accounts (Task 10; TB-32, OD-11)
    path("admin/accounts", views.AccountsView.as_view(), name="admin-accounts"),
    # N-8 / TD-25: in-authority lookup for PROCTOR grantors
    path("admin/accounts/lookup", views.AccountLookupView.as_view(), name="admin-account-lookup"),
    path(
        "admin/accounts/<int:account_id>/suspend",
        views.AccountSuspendView.as_view(),
        name="admin-account-suspend",
    ),
    path(
        "admin/accounts/<int:account_id>/reinstate",
        views.AccountReinstateView.as_view(),
        name="admin-account-reinstate",
    ),
    path("admin/accounts/<int:account_id>/role", views.AccountRoleView.as_view(), name="admin-account-role"),
    path(  # ED-C4: restore a taken-over participant account
        "admin/accounts/<int:account_id>/recover",
        views.AccountRecoverView.as_view(),
        name="admin-account-recover",
    ),
    # Admin: the external approval queue (FR-TEAM-11; TB-34)
    path("admin/accounts/external", views.ExternalQueueView.as_view(), name="admin-external-queue"),
    path(
        "admin/accounts/external/<int:account_id>/decision",
        views.ExternalDecisionView.as_view(),
        name="admin-external-decision",
    ),
    path(
        "admin/accounts/<int:account_id>/credential-setup",
        views.CredentialSetupView.as_view(),
        name="admin-credential-setup",
    ),
    path(
        "admin/accounts/<int:account_id>/force-password-reset",
        views.ForcePasswordResetView.as_view(),
        name="admin-force-password-reset",
    ),
    path(
        "admin/accounts/<int:account_id>/id-document",
        views.IdDocumentView.as_view(),
        name="admin-id-document",
    ),
]
