# ruff: noqa: S608, E501
"""The registration migrations (plan section 4; SD-14, TD-41 (a), TD-42): the executor takes `registrations` to
zero and forward again with NO post-migrate signal, so the runtime role's refusals prove the REVOKE inside `0001`
(the 4.7a H-1 pattern); `0002` unapplies and reapplies its composite keys; the reverse guards refuse while any
row exists; the festival hold column round-trips."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from tests.registrations.helpers import all_immediate, checkout, fire_deferred, make_event

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
KEYS = (
    "registrations_registration_reservation_fk",
    "registrations_registration_option_fk",
    "registrations_registration_config_fk",
    "registrations_lineitem_registration_fk",
    "registrations_lineitem_config_fk",
    "registrations_reservation_expiry_fk",
)


def _privileges(table: str) -> dict[str, bool]:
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


@pytest.mark.srs("FR-DATA-6", "FR-AUD-3", scope="infrastructure")
def test_0001_alone_commits_without_runtime_update_delete_or_truncate_on_the_two_history_tables():
    """Mutation (expected, not yet run): moving the REVOKE out of 0001 leaves the privileges here."""
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("registrations", None)])
    assert not _exists("registrations_registrationorder")
    executor.loader.build_graph()
    executor.migrate([("registrations", "0001_initial")])
    try:
        for table in ("registrations_orderlineitem", "registrations_orderstatechange"):
            assert _privileges(table) == {
                "SELECT": True,
                "INSERT": True,
                "UPDATE": False,
                "DELETE": False,
                "TRUNCATE": False,
            }
        assert _privileges("registrations_registrationorder")["UPDATE"]
    finally:
        _restore_leaf(executor)
    assert _exists("registrations_orderstatechange")


def test_0002_unapplies_and_reapplies_its_composite_keys_all_not_deferrable():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("registrations", "0001_initial")])
    names = "(" + ", ".join(f"'{k}'" for k in KEYS) + ")"
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM pg_constraint WHERE conname IN {names}")
        assert cursor.fetchone()[0] == 0
    executor.loader.build_graph()
    executor.migrate([("registrations", "0002_composite_keys")])
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT count(*), bool_and(NOT condeferrable) FROM pg_constraint WHERE conname IN {names}"
        )
        assert cursor.fetchone() == (6, True)  # TD-41 (a)
    _restore_leaf(executor)


@pytest.mark.srs("FR-DATA-6", scope="infrastructure")
def test_the_reverse_refuses_while_any_registration_row_exists(shopper):
    """TD-42. Mutation (expected, not yet run): without the reverse guard the rows would be dropped."""
    _, client = shopper
    assert checkout(client, [make_event()], 10000).status_code == 201
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("registrations", None)])
    finally:
        _restore_leaf(executor)
    assert _exists("registrations_registrationorder")


def test_the_festival_reverse_refuses_while_the_hold_is_not_the_default_or_an_order_exists(shopper):
    from apps.festival.models import PlatformSettings

    _, client = shopper
    fire_deferred()
    PlatformSettings.objects.filter(pk=1).update(registration_hold_minutes=25)
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="not the default 20"):
            executor.migrate([("festival", "0007_payment_settings")])
    finally:
        _restore_leaf(executor)
    PlatformSettings.objects.filter(pk=1).update(registration_hold_minutes=20)
    assert checkout(client, [make_event()], 10000).status_code == 201
    fire_deferred()
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            MigrationExecutor(connection).migrate([("festival", "0007_payment_settings")])
    finally:
        _restore_leaf(MigrationExecutor(connection))


def test_the_events_option_key_migration_round_trips():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("registrations", None)])  # the composite key to options goes first
    executor.loader.build_graph()
    executor.migrate([("events", "0002_current_config_fk")])
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'events_option_owner_key'")
        assert cursor.fetchone()[0] == 0
    _restore_leaf(executor)
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'events_option_owner_key'")
        assert cursor.fetchone()[0] == 1


def _refuses_0004_reverse():
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="confirmation data exists"):
            executor.migrate([("registrations", "0003_order_payment_link")])
    finally:
        _restore_leaf(executor)


@pytest.mark.srs("FR-DATA-6", scope="infrastructure")
@pytest.mark.parametrize("kind", ["confirmed", "failed", "zero_total"])
def test_the_0004_reverse_refuses_while_confirmation_data_exists(shopper, kind):
    """TD-42, review L-4: a CONFIRMED row (and its PAID order), a FAILED order, or a ZERO_TOTAL history row."""
    from tests.payments.helpers import capture_event, deliver, webhook
    from tests.registrations.test_confirmation import start

    _, client = shopper
    if kind == "zero_total":
        assert checkout(client, [make_event(fee=0)], 0).status_code == 201
    else:
        payment, _ = start(client, [make_event(fee=10000)], 10000)
        if kind == "confirmed":
            assert deliver(payment).status_code == 200
        else:
            assert webhook(capture_event(payment, event="order.failed")).status_code == 200
    all_immediate()
    _refuses_0004_reverse()
