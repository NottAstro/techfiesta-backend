# ruff: noqa: E501, S608  (long fixed SQL text and statements)
"""The top-up migrations (plan section 4; SD-14, TD-41 (a), TD-42; adoption L-5, L-6): the executor takes
`topups` to zero and forward again with NO post-migrate signal, so the runtime role's refusals prove the REVOKE
inside `0001` (the 4.7a H-1 pattern); the reverse refuses while any row exists; `festival.0010` reverses only
while every top-up setting is its default."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from tests.ledger.helpers import all_immediate
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
KEYS = "('topups_pending_entry_fk', 'topups_credit_entry_fk', 'topups_topuppayment_payment_fk')"


def _runtime_privileges(table: str) -> dict[str, bool]:
    checks = ", ".join(f"has_table_privilege(%s, %s, '{p}')" for p in PRIVILEGES)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {checks}", [settings.DB_RUNTIME_ROLE, table] * len(PRIVILEGES))
        return dict(zip(PRIVILEGES, cursor.fetchone(), strict=True))


def _restore_leaf(executor: MigrationExecutor, app: str) -> None:
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes(app))


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_0001_alone_commits_without_runtime_update_delete_or_truncate_on_the_link():
    """Mutation (expected, not yet run): moving the REVOKE out of 0001 leaves the privileges here."""
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("topups", None)])
    assert not _exists("topups_topuppayment") and not _exists("topups_topup")
    executor.loader.build_graph()
    executor.migrate([("topups", "0001_initial")])
    try:
        assert _runtime_privileges("topups_topuppayment") == {
            "SELECT": True,
            "INSERT": True,
            "UPDATE": False,
            "DELETE": False,
            "TRUNCATE": False,
        }
        assert _runtime_privileges("topups_topup")["UPDATE"] is True  # the resolution UPDATE needs it
    finally:
        _restore_leaf(executor, "topups")
    assert _exists("topups_topup")


@pytest.mark.srs("FR-TOP-11", "infrastructure", scope="infrastructure")
def test_0002_unapplies_and_reapplies_its_composite_keys_and_none_is_deferrable():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("topups", "0001_initial")])
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM pg_constraint WHERE conname IN {KEYS}")
        assert cursor.fetchone()[0] == 0
    executor.loader.build_graph()
    executor.migrate([("topups", "0002_composite_keys")])
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT count(*), bool_and(NOT condeferrable) FROM pg_constraint WHERE conname IN {KEYS}"
        )
        assert cursor.fetchone() == (3, True)  # TD-41 (a)
    _restore_leaf(executor, "topups")


@pytest.mark.srs("FR-TOP-11", "infrastructure", scope="infrastructure")
def test_the_reverse_refuses_while_any_top_up_exists():
    """TD-42. Mutation (expected, not yet run): without the reverse guard the rows would be dropped with the
    tables."""
    tw.open_topups(10)
    tw.started(tw.signed_in(), 10000)
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("topups", None)])
        executor.loader.build_graph()
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("topups", "0001_initial")])  # unapplying 0002 alone is guarded too
    finally:
        _restore_leaf(executor, "topups")
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM topups_topup")
        assert cursor.fetchone()[0] == 1


@pytest.mark.srs("FR-TOP-1", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    "assignment",
    [
        "topup_coins_per_rupee = 10",
        "topup_min_amount_paise = 10000",
        "topup_max_total_paise = 50000",
        "topup_initiations_per_participant = 11",
        "topup_initiation_window_minutes = 61",
    ],
)
def test_festival_0010_reverse_refuses_while_any_top_up_setting_is_not_its_default(assignment):
    """TD-42 on the settings migration (`IS DISTINCT FROM`, so a NULL is never skipped). Mutation (expected,
    not yet run): without it the Admin's rate would be dropped with the column."""
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE festival_platformsettings SET {assignment} WHERE id = 1")
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="not its default"):
            executor.migrate([("festival", "0007_payment_settings")])
    finally:
        _restore_leaf(executor, "festival")
        _restore_leaf(executor, "topups")


@pytest.mark.srs("FR-TOP-1", "infrastructure", scope="infrastructure")
def test_festival_0010_reverses_and_reapplies_when_nothing_is_set():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("festival", "0007_payment_settings")])
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'festival_platformsettings' "
            "AND column_name LIKE 'topup_%'"
        )
        assert cursor.fetchone()[0] == 0
    _restore_leaf(executor, "festival")
    _restore_leaf(executor, "topups")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT topup_coins_per_rupee, topup_initiations_per_participant, topup_initiation_window_minutes "
            "FROM festival_platformsettings WHERE id = 1"
        )
        assert cursor.fetchone() == (None, 10, 60)
