"""System checks for the database role model (FR-DATA-6, FR-DATA-16; TB-50)."""

from __future__ import annotations

from django.apps import apps
from django.conf import settings
from django.core.checks import Error, Tags, register

from apps.core.db import privileges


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


@register(Tags.models)
def append_only_tables_are_model_tables(app_configs, **kwargs):
    """Every registered append-only table must be the table of an installed model (FR-AUD-3, FR-DATA-16).

    Privilege reconciliation skips a registered table that does not exist yet, so a misspelled registration
    would otherwise leave the real table without its REVOKE, silently. The comparison is with the model
    registry, never the database, so a table whose migration has not been applied yet is still accepted.
    """
    model_tables = {model._meta.db_table for model in apps.get_models(include_auto_created=True)}
    return [
        Error(
            f"Append-only table {table!r} is not the table of any installed model.",
            hint="Register the model's exact _meta.db_table with register_append_only().",
            id="core.E002",
        )
        for table in sorted(privileges.APPEND_ONLY_TABLES - model_tables)
    ]
