"""System checks for the database role model (FR-DATA-6, FR-DATA-16; TB-50)."""

from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.security, deploy=True)
def runtime_connects_as_restricted_role(app_configs, **kwargs):
    """In deployment the application must connect as the runtime role, never as the table owner."""
    user = settings.DATABASES["default"].get("USER")
    if user == settings.DB_OWNER_ROLE:
        return [
            Error(
                "The application connects to the database as the migration-owner role.",
                hint="Deploy with TF_DB_ROLE=runtime; use the owner role only to run migrations.",
                id="core.E001",
            )
        ]
    return []
