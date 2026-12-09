# ruff: noqa: S101  (test assertions)
"""`notifications.0002_email_templates` (4.7a plan §4; review H-1, L-4).

The migration executor emits no post-migrate signal, so the REVOKE below is the migration's own (SD-14), not
the reconciliation's. Everything runs inside the test's transaction on the throwaway database. Deferred
constraints are made immediate first, as a migration cannot ALTER a table with pending trigger events.
"""

from __future__ import annotations

import importlib

import pytest
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

from apps.notifications.models import EmailTemplateVersion
from tests.notifications.template_helpers import admin

pytestmark = pytest.mark.django_db

FK = "notif_email_template_version_fk"
TABLE = "notifications_emailtemplateversion"
BACK = [("notifications", "0001_initial")]
FORWARD = [("notifications", "0002_email_templates")]


def _migrate(targets) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    MigrationExecutor(connection).migrate(targets)


def _migrate_to_latest() -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


def _scalar(sql: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
    return row[0] if row else None


def _table_exists() -> bool:
    return _scalar("SELECT to_regclass(%s) IS NOT NULL", [f"public.{TABLE}"])


def _has_column() -> bool:
    return bool(
        _scalar(
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_name = 'notifications_emaillog' AND column_name = 'template_version'"
        )
    )


def test_0002_revokes_update_delete_and_truncate_in_its_own_transaction():
    """H-1. Re-run 0002 with no post-migrate reconciliation: the runtime role must already be refused.
    Mutation caught: no REVOKE step in the migration (the table would commit with every privilege until the
    next reconciliation)."""
    _migrate(BACK)
    try:
        assert not _table_exists()
        _migrate(FORWARD)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT has_table_privilege(%s, %s, p)"
                " FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) AS p",
                ["techfiesta_app", TABLE],
            )
            assert [row[0] for row in cursor.fetchall()] == [True, True, False, False, False]
    finally:
        _migrate_to_latest()


def test_the_migration_keeps_the_foreign_key_in_0002_and_ends_with_the_reverse_guard():
    """L-4. Mutation caught: another operation after the guard (it would not run first on the way back), no
    REVOKE step before the column is added, or the key left out."""
    module = importlib.import_module("apps.notifications.migrations.0002_email_templates")
    operations = module.Migration.operations
    kinds = [type(op).__name__ for op in operations]
    assert kinds[0] == "CreateModel" and kinds[1] == "RunPython"
    assert operations[1].code is module.revoke_history_mutation
    last = operations[-1]
    assert kinds[-1] == "RunSQL" and last.sql == last.noop
    assert "cannot be reversed while email template versions exist" in last.reverse_sql
    assert FK in operations[-2].sql and FK in operations[-2].reverse_sql
    assert module.Migration.dependencies[0] == ("notifications", "0001_initial")
    assert _scalar("SELECT 1 FROM pg_constraint WHERE conname = %s", [FK]) == 1
    assert _scalar("SELECT 1 FROM pg_constraint WHERE conname = 'notif_tplv_key_version_key'") == 1


def test_reversing_0002_is_refused_while_any_version_exists_and_allowed_when_none_does():
    """Mutation caught: no guard (the table, every saved text and its author would be dropped). Forward and
    back twice when no version exists."""
    who = admin()
    row = EmailTemplateVersion.objects.create(
        template_key="password_changed", version=1, uses_default=False, subject="S", body="B", reason="R",
        changed_by=who,
    )  # fmt: skip
    try:
        with pytest.raises(DatabaseError, match="cannot be reversed while email template versions exist"):
            _migrate(BACK)
        assert _table_exists() and _has_column()  # the refusal left everything alone
        assert EmailTemplateVersion.objects.filter(pk=row.pk).exists()
        EmailTemplateVersion.objects.filter(
            pk=row.pk
        ).delete()  # as the owner role, on the throwaway database
        for _ in range(2):
            _migrate(BACK)
            assert not _table_exists() and not _has_column()
            assert _scalar("SELECT 1 FROM pg_constraint WHERE conname = %s", [FK]) is None
            _migrate_to_latest()
            assert _table_exists() and _has_column()
            assert _scalar("SELECT 1 FROM pg_constraint WHERE conname = %s", [FK]) == 1
    finally:
        _migrate_to_latest()
