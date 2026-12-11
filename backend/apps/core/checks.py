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


@register(Tags.security)
def payment_fake_gateway_only_in_debug_or_test(app_configs, **kwargs):
    """Owner requirement (4.5, OD-01): no simulated payment success in production. The fake gateway may be
    selected
    only when DEBUG is true or the test settings allow it; anywhere else this is an ERROR on every `manage.py
    check`, `migrate` and `runserver`, so a production-type settings module that selects it cannot start.
    Reads the settings only; it imports nothing from `payments`."""
    if getattr(settings, "PAYMENT_PROVIDER", "none") == "fake" and not (
        settings.DEBUG or getattr(settings, "PAYMENT_FAKE_ALLOWED", False)
    ):
        return [
            Error(
                "The fake payment gateway is selected outside DEBUG and the test settings.",
                hint="Set TF_PAYMENT_PROVIDER to a live provider (OD-01), or leave it unset.",
                id="payments.E001",
            )
        ]
    return []


@register(Tags.security, deploy=True)
def payment_webhook_secrets_are_long(app_configs, **kwargs):
    """4.5 (NFR-SEC-4): in deployment every webhook secret that is configured is at least 32 characters."""
    problems = []
    if any(len(secret) < 32 for secret in getattr(settings, "PAYMENT_WEBHOOK_SECRETS", [])):
        problems.append(
            Error(
                "A payment webhook secret is shorter than 32 characters.",
                hint="Use a random secret of at least 32 characters in TF_PAYMENT_WEBHOOK_SECRETS.",
                id="payments.E002",
            )
        )
    return problems
