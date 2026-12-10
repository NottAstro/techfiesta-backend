from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Identity & Accounts (SRS §1.7): the Account model, and in Phase 2 signup, OTP and credentials."""

    name = "apps.accounts"
    label = "accounts"
