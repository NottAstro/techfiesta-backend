"""The redemption migrations (4.12a plan section 4; SD-14, TD-41 (a), TD-42): the executor takes `redemption`
back to zero and forward again with NO post-migrate signal, so the runtime role's refusals prove the REVOKE
inside `0001` (the 4.7a H-1 pattern); the reverse of each migration refuses while any row exists."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.core.db import privileges
from tests.ledger.helpers import all_immediate
from tests.redemption.world import make_item, make_movement, make_world, refusal

pytestmark = pytest.mark.django_db

PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
TABLES = (
    "redemption_vendor",
    "redemption_inventoryitem",
    "redemption_allocation",
    "redemption_redemption",
    "redemption_stockmovement",
)
COMPOSITE = (
    "redemption_allocation_scope_fk",
    "redemption_assignment_fk",
    "redemption_hold_entry_fk",
    "redemption_debit_fk",
    "redemption_settlement_fk",
    "redemption_return_fk",
    "redemption_hold_row_fk",
    "redemption_movement_scope_fk",
    "redemption_movement_allocation_fk",
    "redemption_movement_redemption_fk",
)


def _runtime_privileges(table: str) -> dict[str, bool]:
    checks = ", ".join(f"has_table_privilege(%s, %s, '{p}')" for p in PRIVILEGES)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {checks}", [settings.DB_RUNTIME_ROLE, table] * len(PRIVILEGES))
        return dict(zip(PRIVILEGES, cursor.fetchone(), strict=True))


def _restore_leaf(executor: MigrationExecutor) -> None:
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


def _constraints() -> list[tuple[str, bool, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname, condeferrable, confmatchtype FROM pg_constraint WHERE conname = ANY(%s)",
            [list(COMPOSITE)],
        )
        return sorted(cursor.fetchall())


@pytest.mark.srs("FR-RDM-22", "FR-DATA-16", scope="infrastructure")
def test_0001_alone_commits_without_runtime_update_delete_or_truncate_on_movements():
    """Mutation (expected, not yet run): moving the REVOKE out of 0001 leaves the privileges here."""
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("redemption", None)])
    assert not any(_exists(table) for table in TABLES)
    executor.loader.build_graph()
    executor.migrate([("redemption", "0001_initial")])
    try:
        assert _runtime_privileges("redemption_stockmovement") == {
            "SELECT": True,
            "INSERT": True,
            "UPDATE": False,
            "DELETE": False,
            "TRUNCATE": False,
        }
        for table in TABLES[:-1]:
            assert _runtime_privileges(table)["UPDATE"] and _runtime_privileges(table)["DELETE"]
        assert _constraints() == []  # no composite key before 0002
    finally:
        _restore_leaf(executor)
    assert all(_exists(table) for table in TABLES)


@pytest.mark.srs("FR-RDM-22", "FR-DATA-16", scope="infrastructure")
def test_the_runtime_role_can_insert_and_read_movements_but_never_change_or_delete_them(as_runtime_role):
    movement = make_movement(make_item())
    with as_runtime_role():
        update = "UPDATE redemption_stockmovement SET reason = 'x' WHERE id = %s"
        assert refusal(lambda: _execute(update, [movement.pk])) == "42501"
        assert (
            refusal(lambda: _execute("DELETE FROM redemption_stockmovement WHERE id = %s", [movement.pk]))
            == "42501"
        )
        assert refusal(lambda: _execute("TRUNCATE redemption_stockmovement")) == "42501"
        _execute("SELECT count(*) FROM redemption_stockmovement")
    assert privileges.privilege_problems() == []
    assert "redemption_stockmovement" in privileges.APPEND_ONLY_TABLES


def _execute(statement, params=()):
    with connection.cursor() as cursor:
        cursor.execute(statement, params)


@pytest.mark.srs("FR-RDM-13", scope="infrastructure")
def test_0002_unapplies_and_reapplies_its_composite_keys_twice():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("redemption", "0002_composite_keys")])
    try:
        for _ in range(2):
            executor.loader.build_graph()
            executor.migrate([("redemption", "0001_initial")])
            assert _constraints() == []
            executor.loader.build_graph()
            executor.migrate([("redemption", "0002_composite_keys")])
            # All ten exist, none deferrable (TD-41 (a)), every one MATCH SIMPLE.
            assert [(name, deferrable, match) for name, deferrable, match in _constraints()] == [
                (name, False, "s") for name in sorted(COMPOSITE)
            ]
    finally:
        _restore_leaf(executor)


@pytest.mark.srs("FR-RDM-22", scope="infrastructure")
def test_0001_runs_back_and_forward_twice_leaving_the_triggers_in_place():
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        for _ in range(2):
            executor.loader.build_graph()
            executor.migrate([("redemption", None)])
            assert not any(_exists(table) for table in TABLES)
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_proc WHERE proname LIKE 'redemption\\_%'")
                assert cursor.fetchone()[0] == 0  # no function survives the reverse
            executor.loader.build_graph()
            executor.migrate(executor.loader.graph.leaf_nodes())
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                    "WHERE c.relname LIKE 'redemption\\_%' AND NOT t.tgisinternal"
                )
                assert (
                    cursor.fetchone()[0] == 6 + 6
                )  # one row guard and one TRUNCATE guard per table (0001 + 0003)
    finally:
        _restore_leaf(executor)


@pytest.mark.srs("FR-RDM-22", scope="infrastructure")
def test_the_reverse_of_0001_refuses_while_any_redemption_row_exists():
    """TD-42. Mutation (expected, not yet run): without the reverse guard the rows would be dropped with the
    tables."""
    make_world()
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("redemption", None)])
    finally:
        _restore_leaf(executor)
    assert all(_exists(table) for table in TABLES)


@pytest.mark.srs("FR-RDM-22", scope="infrastructure")
def test_the_reverse_of_0002_refuses_while_any_redemption_or_movement_exists():
    make_world()
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("redemption", "0001_initial")])
    finally:
        _restore_leaf(executor)
    assert len(_constraints()) == len(COMPOSITE)


@pytest.mark.srs("FR-DATA-6", scope="infrastructure")
def test_only_the_timestamps_have_a_database_default_and_no_default_is_parametrised():
    """Plan section 4 (TD-41 (a)): no parametrised `db_default`; the services write every other value."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name, column_default FROM information_schema.columns "
            "WHERE table_name = ANY(%s) AND column_default IS NOT NULL",
            [list(TABLES)],
        )
        rows = cursor.fetchall()
    assert {column for _, column, _ in rows} <= {"created_at", "updated_at"}
    assert all(
        "now()" in default.lower() or "statement_timestamp" in default.lower() for _, _, default in rows
    )
