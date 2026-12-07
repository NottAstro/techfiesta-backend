"""The runtime role never holds UPDATE, DELETE or TRUNCATE on the audit table, not even between migration
steps (FR-AUD-3, FR-DATA-16; CP-1 review fixes)."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import ProgrammingError, connection
from django.db.migrations.executor import MigrationExecutor
from psycopg import sql

from apps.core.db import privileges

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-AUD-3", "FR-DATA-16")]

PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
APPEND_ONLY = {"SELECT": True, "INSERT": True, "UPDATE": False, "DELETE": False, "TRUNCATE": False}


def _runtime_privileges(table: str) -> dict[str, bool]:
    role = settings.DB_RUNTIME_ROLE
    checks = ", ".join(f"has_table_privilege(%s, %s, '{p}')" for p in PRIVILEGES)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {checks}", [role, table] * len(PRIVILEGES))
        return dict(zip(PRIVILEGES, cursor.fetchone(), strict=True))


def test_migration_0001_on_its_own_commits_without_runtime_update_delete_or_truncate():
    # Re-run 0001 in isolation: no post_migrate reconciliation follows a MigrationExecutor run, so this proves
    # the REVOKE happens inside 0001's own transaction rather than being patched up afterwards.
    executor = MigrationExecutor(connection)
    executor.migrate([("audit", None)])
    executor.loader.build_graph()
    executor.migrate([("audit", "0001_initial")])
    try:
        assert _runtime_privileges("audit_auditlog") == APPEND_ONLY
    finally:
        executor.loader.build_graph()
        executor.migrate([("audit", "0002_append_only_trigger")])


def test_after_a_full_migration_the_runtime_role_can_only_insert_and_read():
    assert _runtime_privileges("audit_auditlog") == APPEND_ONLY


def test_reconciliation_is_all_or_nothing(monkeypatch):
    # A table whose runtime privileges were removed: the blanket GRANT would restore them.
    app = sql.Identifier(settings.DB_RUNTIME_ROLE).as_string(connection.connection)
    with connection.cursor() as cursor:
        cursor.execute("CREATE TABLE reconcile_probe (id int)")
        cursor.execute(f"REVOKE ALL ON reconcile_probe FROM {app}")
        cursor.execute("CREATE INDEX zz_reconcile_probe_idx ON reconcile_probe (id)")
    # The REVOKE step then fails part-way: the registered name exists but is an index, on which PostgreSQL
    # refuses REVOKE (42809). (An absent registered table no longer fails: it is skipped, CP-1 finding R-1.)
    monkeypatch.setattr(privileges, "APPEND_ONLY_TABLES", {"audit_auditlog", "zz_reconcile_probe_idx"})

    with pytest.raises(ProgrammingError) as refused:
        privileges.reconcile_privileges()
    # 42809 wrong_object_type: the injected failure, and nothing else, stopped the reconciliation.
    assert refused.value.__cause__.sqlstate == "42809"

    # The GRANT was rolled back with the failed REVOKE: nothing was left half-applied.
    assert _runtime_privileges("reconcile_probe")["SELECT"] is False
    assert _runtime_privileges("audit_auditlog") == APPEND_ONLY
