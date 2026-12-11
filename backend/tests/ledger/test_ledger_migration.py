# ruff: noqa: S608, S311  (fixed SQL text; seeded generators, not cryptography)
"""The ledger migrations (4.4a plan section 4; SD-14, TD-41 (a), TD-42): the executor takes `ledger` back
to zero
and forward again with NO post-migrate signal, so the runtime role's refusals prove the REVOKE inside `0001`
(the 4.7a H-1 pattern); the reverse refuses while any row exists."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.ledger.types import EntryType
from tests.ledger.helpers import all_immediate, credit, make_participant

pytestmark = pytest.mark.django_db

PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")


def _runtime_privileges(table: str) -> dict[str, bool]:
    checks = ", ".join(f"has_table_privilege(%s, %s, '{p}')" for p in PRIVILEGES)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {checks}", [settings.DB_RUNTIME_ROLE, table] * len(PRIVILEGES))
        return dict(zip(PRIVILEGES, cursor.fetchone(), strict=True))


def _restore_leaf(executor: MigrationExecutor) -> None:
    """Deliberate change (4.4b plan section 11.3): the tests used to restore `0002_composite_keys` by name;
    with `0003` and `0004` present that would leave the schema behind, so they restore the `ledger` leaf
    node.

    Deliberate change (4.12a plan section 13.2): `leaf_nodes()` of every app, because `redemption` and
    `predictions` (4.10 review M-5) depend on `ledger`; unapplying `ledger` unapplies them, and restoring
    only the `ledger` leaf would leave `redemption`
    unapplied for the rest of the session."""
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


@pytest.mark.srs("FR-LDG-12", "FR-DATA-6", scope="infrastructure")
def test_0001_alone_commits_without_runtime_update_delete_or_truncate_on_entries():
    """Mutation (expected, not yet run): moving the REVOKE out of 0001 leaves the privileges here."""
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("ledger", None)])
    assert not _exists("ledger_ledgerentry")
    executor.loader.build_graph()
    executor.migrate([("ledger", "0001_initial")])
    try:
        assert _runtime_privileges("ledger_ledgerentry") == {
            "SELECT": True,
            "INSERT": True,
            "UPDATE": False,
            "DELETE": False,
            "TRUNCATE": False,
        }
        assert (
            _runtime_privileges("ledger_hold")["UPDATE"] and _runtime_privileges("ledger_balance")["DELETE"]
        )
    finally:
        _restore_leaf(executor)
    assert _exists("ledger_balance")


@pytest.mark.srs("FR-LDG-12", scope="infrastructure")
def test_0002_unapplies_and_reapplies_its_composite_keys():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("ledger", "0001_initial")])
    names = (
        "('ledger_entry_chain_fk', 'ledger_entry_linked_fk', 'ledger_entry_reverses_fk',"
        " 'ledger_hold_entry_fk',"
        " 'ledger_hold_resolution_fk', 'ledger_balance_head_fk')"
    )
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM pg_constraint WHERE conname IN {names}")
        assert cursor.fetchone()[0] == 0
    executor.loader.build_graph()
    executor.migrate([("ledger", "0002_composite_keys")])
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT count(*), bool_and(NOT condeferrable) FROM pg_constraint WHERE conname IN {names}"
        )
        assert cursor.fetchone() == (6, True)  # all six exist, none deferrable (TD-41 (a))
    _restore_leaf(executor)  # 0003 and 0004 were unapplied with it


@pytest.mark.srs("FR-LDG-12", scope="infrastructure")
def test_the_reverse_refuses_while_any_ledger_row_exists():
    """TD-42. Mutation (expected, not yet run): without the reverse guard the rows would be dropped with
    the table."""
    credit(make_participant(), 5, EntryType.QUEST_REWARD)
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("ledger", None)])
    finally:
        _restore_leaf(executor)
    assert _exists("ledger_ledgerentry")
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM ledger_ledgerentry")
        assert cursor.fetchone()[0] == 1
