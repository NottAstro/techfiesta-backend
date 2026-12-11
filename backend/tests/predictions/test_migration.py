"""The 4.10 migrations (plan section 3; TD-41 (a), TD-42; review L-5): `ledger.0005` adds its CHECK NOT VALID
and then validates it, both unapply and reapply, and the reverses refuse while a row they would orphan
exists."""

from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.core.db.privileges import privilege_problems
from apps.predictions.models import Market
from tests.ledger.helpers import credit, hold, make_participant
from tests.predictions.helpers import admin, all_immediate, make_event, new_market

pytestmark = pytest.mark.django_db


def _restore_leaf(executor: MigrationExecutor) -> None:
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


def _check_text(name: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = %s AND conrelid = "
            "'ledger_ledgerentry'::regclass",
            [name],
        )
        return cursor.fetchone()[0]


@pytest.mark.srs("FR-PRD-16", scope="infrastructure")
def test_ledger_0005_adds_the_check_not_valid_then_validates_it():
    out = io.StringIO()
    call_command("sqlmigrate", "ledger", "0005", stdout=out)
    text = out.getvalue()
    assert text.index("NOT VALID") < text.index("VALIDATE CONSTRAINT ledger_entry_linked_shape")
    assert "CREATE UNIQUE INDEX ledger_entry_one_bonus" in text
    backwards = io.StringIO()
    call_command("sqlmigrate", "ledger", "0005", backwards=True, stdout=backwards)
    assert "DROP INDEX ledger_entry_one_bonus" in backwards.getvalue()
    assert "PREDICTION_BONUS" in _check_text("ledger_entry_linked_shape")


@pytest.mark.srs("FR-PRD-16", "FR-LDG-12", scope="infrastructure")
def test_the_three_migrations_unapply_and_reapply_with_their_constraints_and_privileges_intact():
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        executor.migrate(
            [("ledger", "0004_correction_keys")]
        )  # also unapplies predictions, which depends on it
        assert not _exists("predictions_market") and not _exists("predictions_stake")
        assert "PREDICTION_BONUS" not in _check_text("ledger_entry_linked_shape")
        executor.loader.build_graph()
        executor.migrate([("predictions", "0001_initial")])
        assert _exists("predictions_market")
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_constraint WHERE conname LIKE 'predictions_%_fk'")
            assert cursor.fetchone()[0] == 0  # the composite keys are 0002's (TD-41 (a))
    finally:
        _restore_leaf(executor)
    assert _exists("predictions_stake") and "PREDICTION_BONUS" in _check_text("ledger_entry_linked_shape")
    assert privilege_problems() == []


@pytest.mark.srs("FR-PRD-2", scope="infrastructure")
def test_the_predictions_reverse_refuses_while_any_row_exists():
    """TD-42. Mutation (expected, not yet run): without the reverse guard the rows go with the tables."""
    new_market(admin(), make_event(), opened=False)
    assert Market.objects.count() == 1
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("predictions", None)])
    finally:
        _restore_leaf(executor)
    assert _exists("predictions_market")


@pytest.mark.srs("FR-PRD-16", scope="infrastructure")
def test_the_ledger_0005_reverse_refuses_while_a_bonus_exists():
    from apps.ledger.types import HoldKind
    from tests.ledger.helpers import cid, posting

    a = make_participant()
    credit(a, 100)
    placed = hold(a, 10, HoldKind.PREDICTION)
    with posting([a]) as session:
        session.release(hold_id=placed.id, correlation_id=cid())
        session.bonus(hold_id=placed.id, amount=3, correlation_id=cid())
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="PREDICTION_BONUS"):
            executor.migrate([("ledger", "0004_correction_keys")])
    finally:
        _restore_leaf(executor)
