# ruff: noqa: S608  (fixed SQL text)
"""The 4.4b ledger migrations (plan section 4; TD-41 (a), TD-42).

`0003_corrections` and `0004_correction_keys`.

The executor takes the app back to `0002` and forward again with NO post-migrate signal, so the runtime
role's rights here are the migration's own. The reverse of each refuses while any request row exists."""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.core.db.privileges import privilege_problems
from apps.ledger.types import EntryType
from tests.ledger.correction_helpers import adjust, admin, manager, restore_leaf, reverse
from tests.ledger.helpers import all_immediate, credit, make_participant

pytestmark = pytest.mark.django_db

ADJ, REV = "ledger_adjustmentrequest", "ledger_reversalrequest"
FOREIGN_KEYS = (
    "ledger_adjreq_linked_fk",
    "ledger_adjreq_applied_fk",
    "ledger_revreq_target_fk",
    "ledger_revreq_magnitude_fk",
    "ledger_revreq_applied_fk",
)


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


def _count(names) -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_constraint WHERE conname = ANY(%s)", [list(names)])
        return cursor.fetchone()[0]


def _can(table: str, privilege: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT has_table_privilege(%s, %s, %s)", [settings.DB_RUNTIME_ROLE, f"public.{table}", privilege]
        )
        return cursor.fetchone()[0]


def _function_exists() -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_proc WHERE proname = 'ledger_request_guard'")
        return cursor.fetchone()[0] == 1


@pytest.mark.srs("FR-LDG-16", "FR-LDG-17", scope="infrastructure")
def test_0003_and_0004_unapply_and_reapply_with_their_keys_and_the_runtime_role_keeps_dml():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("ledger", "0002_composite_keys")])
    assert not _exists(ADJ) and not _exists(REV) and not _function_exists()
    assert _count(FOREIGN_KEYS) == 0
    try:
        executor.loader.build_graph()
        executor.migrate([("ledger", "0003_corrections")])
        assert _exists(ADJ) and _exists(REV) and _function_exists()
        assert _count(FOREIGN_KEYS) == 0  # the composite keys are 0004's (TD-41 (a))
        for table in (ADJ, REV):  # not append-only: like `ledger_hold`, the runtime role keeps DML
            assert all(_can(table, privilege) for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE")), (
                table
            )
        executor.loader.build_graph()
        executor.migrate([("ledger", "0004_correction_keys")])
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*), bool_and(NOT condeferrable) FROM pg_constraint WHERE conname = ANY(%s)",
                [list(FOREIGN_KEYS)],
            )
            assert cursor.fetchone() == (5, True)
    finally:
        restore_leaf(executor)
    assert _exists(ADJ) and _exists(REV)


@pytest.mark.srs("FR-LDG-12", "FR-DATA-6", scope="infrastructure")
def test_the_leaf_leaves_the_runtime_privileges_compliant_and_the_entry_table_append_only():
    assert privilege_problems() == []


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
def test_the_reverse_refuses_while_any_request_row_exists():
    """TD-42. Mutation (expected, not yet run): without the reverse guard the rows would be dropped with the
    tables."""
    participant = make_participant()
    credit(participant, 100)
    adjust(manager(), participant, amount=5)  # one waiting adjustment
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("ledger", "0002_composite_keys")])
    finally:
        restore_leaf(executor)
    assert _exists(ADJ)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM {ADJ}")
        assert cursor.fetchone()[0] == 1


@pytest.mark.srs("FR-LDG-16", "FR-LDG-17", scope="infrastructure")
@pytest.mark.parametrize("module", ["0003_corrections", "0004_correction_keys"])
@pytest.mark.parametrize("table", ["adjustment", "reversal"])
def test_each_reverse_guard_refuses_on_either_table_and_passes_on_empty_ones(module, table):
    """The guards run on their own, so the 0003 guard is tested even though the 0004 guard runs first on a
    real reverse."""
    guard = importlib.import_module(f"apps.ledger.migrations.{module}").refuse_reverse_while_rows_exist
    editor = SimpleNamespace(connection=connection)
    guard(None, editor)  # empty tables: nothing to refuse
    participant = make_participant()
    target = credit(participant, 50, EntryType.WINNER_REWARD)
    credit(participant, 100)
    if table == "adjustment":
        adjust(admin(), participant, amount=5)
    else:
        reverse(admin(), target.ref)
    with pytest.raises(RuntimeError, match="holds rows"):
        guard(None, editor)


# --- festival.0005 (review L-5) ---------------------------------------------------------------------


def _festival_guard():
    module = importlib.import_module("apps.festival.migrations.0005_adjustment_threshold")
    return lambda: module.refuse_reverse_while_in_use(None, SimpleNamespace(connection=connection))


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_the_festival_0005_reverse_guard_passes_when_nothing_uses_the_threshold():
    _festival_guard()()  # the threshold is null and no request exists: CP-1's round trip is this case


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_the_festival_0005_reverse_guard_refuses_while_the_threshold_is_set():
    """TD-42. Mutation (expected, not yet run): without the guard the column, and the threshold in it, would
    be dropped silently."""
    from apps.festival.models import PlatformSettings

    PlatformSettings.objects.filter(pk=1).update(manual_adjustment_approval_threshold=0)  # zero is "set"
    with pytest.raises(RuntimeError, match="threshold is set"):
        _festival_guard()()


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
@pytest.mark.parametrize("table", ["adjustment", "reversal"])
def test_the_festival_0005_reverse_guard_refuses_while_a_request_exists(table):
    participant = make_participant()
    target = credit(participant, 50, EntryType.WINNER_REWARD)
    credit(participant, 100)
    if table == "adjustment":
        adjust(manager(), participant, amount=5)
    else:
        reverse(admin(), target.ref)
    with pytest.raises(RuntimeError, match="holds rows"):
        _festival_guard()()


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_festival_0005_unapplies_and_reapplies_when_nothing_uses_it():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("festival", "0004_coin_settings")])
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'festival_platformsettings'"
                " AND column_name = 'manual_adjustment_approval_threshold'"
            )
            assert cursor.fetchone()[0] == 0
    finally:
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes("festival"))
