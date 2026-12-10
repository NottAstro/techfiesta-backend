"""Privilege reconciliation after `migrate` when a registered append-only table is absent (CP-1 finding R-1).

Every append-only table registers itself at startup (`register_append_only`), but its table exists only
while its migration is applied. The first two tests drive the real `manage.py migrate` path (`call_command`),
so the post_migrate reconciliation runs exactly as it does in development and deployment: one a rollback, the
other a partial forward migration. The third calls `reconcile_privileges()` directly, with absent names
registered on both sides of a real table. Everything runs inside the test's transaction on the throwaway test
database and is rolled back afterwards; no audit record is changed and no trigger is touched.
"""

from __future__ import annotations

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.core.db import privileges

pytestmark = pytest.mark.django_db

HISTORY = "festival_platformsettingshistory"
AUDIT = "audit_auditlog"
APPEND_ONLY = [True, True, False, False, False]  # SELECT INSERT UPDATE DELETE TRUNCATE
FULL_DML = [True, True, True, True, False]


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


def _runtime_privileges(table: str) -> list[bool]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT has_table_privilege(%s, %s, p)"
            " FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) WITH ORDINALITY AS t(p, n)"
            " ORDER BY n",
            [settings.DB_RUNTIME_ROLE, f"public.{table}"],
        )
        return [row[0] for row in cursor.fetchall()]


def _migrate(*args: str) -> None:
    """`manage.py migrate`, including its post_migrate privilege reconciliation."""
    call_command("migrate", *args, verbosity=0, interactive=False)


def _assert_fully_restored() -> None:
    assert _runtime_privileges(HISTORY) == APPEND_ONLY
    assert _runtime_privileges(AUDIT) == APPEND_ONLY
    assert privileges.privilege_problems() == []


def test_rolling_back_through_migrate_succeeds_when_it_drops_a_registered_append_only_table():
    assert HISTORY in privileges.APPEND_ONLY_TABLES  # registered by FestivalConfig.ready()
    try:
        _migrate("festival", "zero")  # also unapplies accounts 0002/0003, which depend on festival.0001
        # The rollback completed and its reconciliation did not fail on the now-absent registered table.
        assert not _exists(HISTORY)
        assert _runtime_privileges(AUDIT) == APPEND_ONLY  # the audit log stays protected throughout
        assert privileges.privilege_problems() == []
    finally:
        _migrate()
    _assert_fully_restored()


def test_partial_forward_migrate_succeeds_while_a_registered_append_only_table_is_absent():
    # Set up without post_migrate (MigrationExecutor emits none): festival and access both unapplied.
    MigrationExecutor(connection).migrate([("festival", None), ("access", None)])
    assert not _exists(HISTORY)
    try:
        # A partial forward migrate that leaves festival.0001 unapplied. 4.3 deliberate change (TD-38
        # pattern): access.0002 depends on events, which depends on festival, so the target is access.0001.
        _migrate("access", "0001_initial")
        assert _runtime_privileges("access_permissiongrant") == FULL_DML
        assert not _exists(HISTORY)
        assert _runtime_privileges(AUDIT) == APPEND_ONLY
        assert privileges.privilege_problems() == []
    finally:
        _migrate()
    _assert_fully_restored()


def test_reconciliation_skips_absent_registered_tables_and_still_protects_the_present_ones(monkeypatch):
    # Absent names sort both before and after the audit table, so a skip can never end the loop early.
    registered = {"a_absent_append_only", AUDIT, "z_absent_append_only"}
    monkeypatch.setattr(privileges, "APPEND_ONLY_TABLES", registered)
    # The blanket GRANT gives UPDATE/DELETE on the audit table; its REVOKE must still follow.
    privileges.reconcile_privileges()
    assert _runtime_privileges(AUDIT) == APPEND_ONLY
    assert privileges.privilege_problems() == []
