"""Task 2 migrations: atomic, reversible on an empty database, and the seed is idempotent (SD-20).

Everything runs inside the test's transaction on the throwaway test database, which is rolled back afterwards;
no audit record is ever updated or deleted and no trigger is touched.
"""

from __future__ import annotations

import sys
import uuid

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings, PlatformSettingsHistory

pytestmark = pytest.mark.django_db

SEED_AUDIT_ID = uuid.uuid5(uuid.NAMESPACE_URL, "urn:techfiesta:migration:festival.0001:settings-seed:audit")
TASK2_TABLES = (
    "festival_campus",
    "festival_platformsettings",
    "festival_platformsettingshistory",
    "accounts_accountsession",
    "accounts_emailotp",
    "accounts_credentialsetuptoken",
    "accounts_passwordresettoken",
    "accounts_pendingprofilechange",
    "access_permissiongrant",
    "notifications_emaillog",
)
TASK2_ZERO = [
    ("festival", None),
    ("access", None),
    ("notifications", None),
]  # festival zero also unapplies accounts 0002+


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


def _account_columns() -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'accounts_account'"
        )
        return {row[0] for row in cursor.fetchall()}


def _migrate(targets) -> MigrationExecutor:
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    return executor


def _migrate_to_latest() -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


def test_reversing_task2_drops_its_tables_and_columns_and_keeps_the_permanent_seed_audit_record():
    try:
        _migrate(TASK2_ZERO)
        assert not any(_exists(table) for table in TASK2_TABLES)
        assert not {"campus_id", "id_document_ref", "consent_at", "consent_version"} & _account_columns()
        # The seed's audit record is append-only: the reverse cannot remove it, and does not try to.
        assert AuditLog.objects.filter(audit_id=SEED_AUDIT_ID).count() == 1
    finally:
        _migrate_to_latest()
    assert all(_exists(table) for table in TASK2_TABLES)


@pytest.mark.srs("FR-CFG-13", scope="infrastructure")
def test_reapplying_the_seed_recreates_settings_and_history_without_a_duplicate_audit_record():
    _migrate(TASK2_ZERO)
    _migrate_to_latest()
    assert PlatformSettings.objects.get().version == 1
    assert PlatformSettingsHistory.objects.get().version == 1
    assert AuditLog.objects.filter(audit_id=SEED_AUDIT_ID).count() == 1
    assert AuditLog.objects.filter(action="config.changed").count() == 1  # no misleading second seed event


def test_festival_0001_is_all_or_nothing_when_its_seed_fails():
    _migrate(TASK2_ZERO)
    executor = MigrationExecutor(connection)
    migration = executor.loader.graph.nodes[("festival", "0001_initial")]
    seed = next(
        op for op in migration.operations if getattr(op, "code", None) and op.code.__name__ == "seed_settings"
    )
    original = seed.code

    def seed_then_fail(apps, schema_editor):
        original(apps, schema_editor)
        raise RuntimeError("injected failure after the seed wrote its rows")

    seed.code = seed_then_fail
    try:
        with pytest.raises(RuntimeError, match="injected failure"):
            executor.migrate([("festival", "0001_initial")])
        # Tables, REVOKE and seed rows were rolled back together: nothing of festival.0001 persisted.
        assert not _exists("festival_platformsettings")
        assert not _exists("festival_platformsettingshistory")
        assert not _exists("festival_campus")
    finally:
        seed.code = original
        _migrate_to_latest()
    assert PlatformSettings.objects.get().version == 1


def test_festival_0001_rolls_back_a_newly_inserted_seed_audit_record(monkeypatch):
    # CP-1 finding R-2: drive the fresh-install path, so the seed's audit INSERT really executes, then fail
    # before the migration's transaction commits. An unused deterministic audit_id makes the INSERT path run
    # without touching the permanent seed record; nothing is ever updated or deleted.
    fresh_audit_id = uuid.uuid5(uuid.NAMESPACE_URL, "urn:techfiesta:test:festival.0001:seed-atomicity")
    assert not AuditLog.objects.filter(audit_id=fresh_audit_id).exists()
    _migrate(TASK2_ZERO)
    executor = MigrationExecutor(connection)
    migration = executor.loader.graph.nodes[("festival", "0001_initial")]
    migration_module = sys.modules[migration.__module__]
    seed = next(
        op for op in migration.operations if getattr(op, "code", None) and op.code.__name__ == "seed_settings"
    )
    original = seed.code
    inside_transaction = {}

    def seed_then_fail(apps, schema_editor):
        original(apps, schema_editor)
        inside_transaction["settings"] = apps.get_model("festival", "PlatformSettings").objects.count()
        inside_transaction["history"] = apps.get_model("festival", "PlatformSettingsHistory").objects.count()
        inside_transaction["audit"] = (
            apps.get_model("audit", "AuditLog").objects.filter(audit_id=fresh_audit_id).count()
        )
        raise RuntimeError("injected failure after the seed inserted its audit record")

    seed.code = seed_then_fail
    try:
        with monkeypatch.context() as patch:
            patch.setattr(migration_module, "SEED_AUDIT_ID", fresh_audit_id)
            with pytest.raises(RuntimeError, match="injected failure"):
                executor.migrate([("festival", "0001_initial")])
        # All three rows existed inside the migration's transaction: the audit INSERT really executed.
        assert inside_transaction == {"settings": 1, "history": 1, "audit": 1}
        # The failure rolled all of them back together, with the tables that held the settings and history.
        assert not AuditLog.objects.filter(audit_id=fresh_audit_id).exists()
        assert not _exists("festival_platformsettings")
        assert not _exists("festival_platformsettingshistory")
        # The permanent seed record is untouched.
        assert AuditLog.objects.filter(audit_id=SEED_AUDIT_ID).count() == 1
    finally:
        seed.code = original
        _migrate_to_latest()
    assert AuditLog.objects.filter(action="config.changed").count() == 1


def test_festival_0001_revokes_history_mutation_in_its_own_transaction():
    # Re-run festival.0001 without the post_migrate reconciliation (MigrationExecutor emits none).
    _migrate(TASK2_ZERO)
    try:
        _migrate([("festival", "0001_initial")])
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT has_table_privilege(%s, 'festival_platformsettingshistory', p)"
                " FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) AS p",
                ["techfiesta_app"],
            )
            assert [row[0] for row in cursor.fetchall()] == [True, True, False, False, False]
    finally:
        _migrate_to_latest()
