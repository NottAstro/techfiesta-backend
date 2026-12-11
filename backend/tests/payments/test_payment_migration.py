# ruff: noqa: E501, S608  (long fixed SQL text and statements)
"""The payments migrations (4.5 plan section 4; SD-14, TD-41 (a), TD-42; adoption section 3 item 5): the executor
takes `payments` to zero and forward again with NO post-migrate signal, so the runtime role's refusals prove the
REVOKE inside `0001` (the 4.7a H-1 pattern); the reverse refuses while any row exists; `festival.0006` and
`idempotency.0001` reverse only while unused."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from tests.ledger.helpers import all_immediate
from tests.payments.helpers import payer
from tests.payments.schema_helpers import insert_history, insert_payment

pytestmark = pytest.mark.django_db
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")


def _runtime_privileges(table: str) -> dict[str, bool]:
    checks = ", ".join(f"has_table_privilege(%s, %s, '{p}')" for p in PRIVILEGES)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {checks}", [settings.DB_RUNTIME_ROLE, table] * len(PRIVILEGES))  # noqa: S608
        return dict(zip(PRIVILEGES, cursor.fetchone(), strict=True))


def _restore_leaf(executor: MigrationExecutor, app: str) -> None:
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes(app))


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_0001_alone_commits_without_runtime_update_delete_or_truncate_on_history():
    """Mutation (expected, not yet run): moving the REVOKE out of 0001 leaves the privileges here."""
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("payments", None)])
    assert not _exists("payments_paymenthistory")
    executor.loader.build_graph()
    executor.migrate([("payments", "0001_initial")])
    try:
        assert _runtime_privileges("payments_paymenthistory") == {
            "SELECT": True,
            "INSERT": True,
            "UPDATE": False,
            "DELETE": False,
            "TRUNCATE": False,
        }
        assert (
            _runtime_privileges("payments_payment")["UPDATE"]
            and _runtime_privileges("payments_webhookreceipt")["DELETE"]
        )
    finally:
        _restore_leaf(executor, "payments")
    assert _exists("payments_webhookreceipt")


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_0002_unapplies_and_reapplies_its_composite_keys():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("payments", "0001_initial")])
    names = "('pay_decided_receipt_fk', 'hist_chain_fk', 'hist_receipt_fk')"
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM pg_constraint WHERE conname IN {names}")  # noqa: S608
        assert cursor.fetchone()[0] == 0
    executor.loader.build_graph()
    executor.migrate([("payments", "0002_composite_keys")])
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT count(*), bool_and(NOT condeferrable) FROM pg_constraint WHERE conname IN {names}"
        )  # noqa: S608
        assert cursor.fetchone() == (3, True)  # all three exist, none deferrable (TD-41 (a))
    _restore_leaf(executor, "payments")


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_the_reverse_refuses_while_any_payment_row_exists():
    """TD-42. Mutation (expected, not yet run): without the reverse guard the rows would be dropped with the
    tables."""
    owner = payer()
    pid = insert_payment(owner.pk)
    insert_history(pid, 1, None, "INITIATED")
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("payments", None)])
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.loader.build_graph()
            executor.migrate([("payments", "0001_initial")])  # unapplying 0002 alone is guarded too
    finally:
        _restore_leaf(executor, "payments")
    assert _exists("payments_payment")
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM payments_payment")
        assert cursor.fetchone()[0] == 1


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_festival_0006_reverse_refuses_while_the_timeout_is_not_the_default():
    """TD-42 reverse guard on the settings migration. Mutation (expected, not yet run): without it the Admin's
    value would be dropped with the column."""
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE festival_platformsettings SET payment_pending_timeout_minutes = 45 WHERE id = 1"
        )
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="not the default"):
            executor.migrate([("festival", "0005_adjustment_threshold")])
    finally:
        _restore_leaf(executor, "festival")
        _restore_leaf(executor, "payments")
    with connection.cursor() as cursor:
        cursor.execute("SELECT payment_pending_timeout_minutes FROM festival_platformsettings WHERE id = 1")
        assert cursor.fetchone()[0] == 45


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
def test_idempotency_0001_reverse_refuses_while_a_record_exists():
    from apps.idempotency import records

    owner = payer()
    records.claim(
        account_id=owner.pk,
        scope="payments-initiate",
        key="key-0000001",
        request_hash="0" * 64,
        resource_ref="PY-00000000",
    )
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("idempotency", None)])
    finally:
        _restore_leaf(executor, "idempotency")
    assert _exists("idempotency_idempotencyrecord")
