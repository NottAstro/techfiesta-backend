"""System check core.E002: every registered append-only table is the table of an installed model.

`reconcile_privileges()` skips a registered table that does not exist (CP-1 finding R-1), so a misspelled
registration would otherwise leave the real table without its REVOKE, silently. The check compares the
registry with the model registry, never with the database, so a table whose migration has not been applied
yet is still accepted. Tests without the django_db mark would fail on any database access.
"""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.core import checks
from apps.core.db import privileges

HISTORY = "festival_platformsettingshistory"
MISSPELLINGS = ["audit_auditlogg", "festival_platformsettingshistroy", "AUDIT_AUDITLOG"]


def test_the_real_registrations_pass_without_touching_the_database():
    assert {"audit_auditlog", HISTORY} <= privileges.APPEND_ONLY_TABLES
    assert checks.append_only_tables_are_model_tables(None) == []


@pytest.mark.parametrize("misspelled", MISSPELLINGS)
def test_a_misspelled_registration_is_reported(monkeypatch, misspelled):
    monkeypatch.setattr(privileges, "APPEND_ONLY_TABLES", privileges.APPEND_ONLY_TABLES | {misspelled})
    errors = checks.append_only_tables_are_model_tables(None)
    assert [error.id for error in errors] == ["core.E002"]
    assert misspelled in errors[0].msg


def test_manage_py_check_refuses_a_misspelled_registration(monkeypatch):
    monkeypatch.setattr(privileges, "APPEND_ONLY_TABLES", {"audit_auditlog", "festival_settings_history"})
    with pytest.raises(SystemCheckError, match="core.E002"):
        call_command("check")


@pytest.mark.django_db
def test_a_registered_table_whose_migration_is_unapplied_still_passes():
    # MigrationExecutor emits no post_migrate; everything is rolled back with the test's transaction.
    executor = MigrationExecutor(connection)
    executor.migrate([("festival", None)])  # also unapplies accounts 0002/0003, which depend on it
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass(%s) IS NULL", [f"public.{HISTORY}"])
            assert cursor.fetchone()[0]  # the table really is absent
        assert checks.append_only_tables_are_model_tables(None) == []
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
