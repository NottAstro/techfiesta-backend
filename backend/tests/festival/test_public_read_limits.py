# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""`festival.0003_public_read_limits` and the three public-read settings (4.2a CS-9, review M-4; TB-54,
TD-14).

The migration executor emits no post-migrate signal. Everything runs inside the test's transaction on the
throwaway database, with deferred constraints made immediate first (a migration cannot ALTER a table with
pending trigger events)."""

from __future__ import annotations

import importlib
import re

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from apps.festival.models import SETTING_FIELDS, PlatformSettings, PlatformSettingsHistory
from apps.festival.service import BOUNDS

pytestmark = [pytest.mark.django_db]

NEW = ("public_reads_per_ip", "public_image_reads_per_ip", "public_read_window_minutes")
DEFAULTS = {"public_reads_per_ip": 6000, "public_image_reads_per_ip": 20000, "public_read_window_minutes": 1}
BACK = [("festival", "0002_festival_configuration")]
CHECK_VIOLATION = "23514"


def _migrate(targets) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    MigrationExecutor(connection).migrate(targets)


def _migrate_to_latest() -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


def _scalar(sql: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
    return row[0] if row else None


def _columns() -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'festival_platformsettings'"
        )
        return {row[0] for row in cursor.fetchall()}


def _positive_columns() -> set[str]:
    definition = _scalar(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'festival_ps_values_positive'"
    )
    return set(re.findall(r"\(?\"?([a-z_]+)\"? > 0", definition))


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_the_three_settings_exist_with_the_decided_defaults_and_bounds():
    """CS-9 / M-4: 6,000 JSON reads and 20,000 image reads per address per one-minute window, TD-14 bounds.

    Mutation caught: a default or a bound that differs from the decision, or a setting missing from the
    bounds."""
    row = PlatformSettings.objects.get()
    assert {name: getattr(row, name) for name in NEW} == DEFAULTS
    assert set(NEW) <= set(SETTING_FIELDS) and set(SETTING_FIELDS) == set(BOUNDS)
    assert BOUNDS["public_reads_per_ip"] == BOUNDS["public_image_reads_per_ip"] == 100_000
    assert BOUNDS["public_read_window_minutes"] == 60  # review B L-4: counters never outlive an hour
    assert row.version == 1  # nothing was seeded or bumped (DP-13)


@pytest.mark.srs("FR-DATA-18", scope="infrastructure")
def test_the_version_1_history_row_keeps_its_original_19_keys():
    """festival.0003 rewrites no history. Mutation caught: a migration that adds the keys to the old
    snapshot."""
    entry = PlatformSettingsHistory.objects.get(version=1)
    assert not set(NEW) & set(entry.after) and len(entry.after) == 19


@pytest.mark.parametrize("field", NEW)
def test_each_new_setting_must_be_positive_in_the_database(field):
    """The generated CHECK covers all 31 integer settings (4.4a: 22 + the redemption hold expiry; 4.12a: + 4
    redemption limits = 27; 4.5 PY-18: + the payment pending timeout = 28; 4.6a1 CK-13: + the registration
    hold = 29; 4.13a AC-16: + 2 accommodation limits = 31; 4.6c1 TM-9: + 2 team lookup limits = 33).
    Mutation caught: a constraint left at 19 columns."""
    # + 4.11a the two top-up initiation limits (31 -> 33; deliberate change, plan section 13.3)
    # + 4.7b1 AN-9 announcement_emails_per_minute (33 -> 34)
    assert set(NEW) <= _positive_columns() and len(_positive_columns()) == 39
    # + 4.6c1 TM-9 the two team lookup limits (34 -> 36); 4.9b + 3 (36 -> 39)
    with pytest.raises(DatabaseError) as refused, transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"UPDATE festival_platformsettings SET {field} = 0 WHERE id = 1")
    assert getattr(refused.value.__cause__, "sqlstate", None) == CHECK_VIOLATION


def test_0003_adds_only_the_three_columns_and_replaces_the_positive_check():
    module = importlib.import_module("apps.festival.migrations.0003_public_read_limits")
    kinds = [type(op).__name__ for op in module.Migration.operations]
    assert kinds == ["AddField"] * 3 + ["RemoveConstraint", "AddConstraint"]
    assert module.Migration.dependencies == [("festival", "0002_festival_configuration")]


def test_0003_runs_forward_and_back_twice_and_leaves_the_row_with_its_defaults():
    """Reversible: back drops the columns and restores the 19-column CHECK; forward gives the defaults again.

    Mutation caught: an irreversible operation, or a reverse that leaves the 29-column constraint behind."""
    try:
        for _ in range(2):
            _migrate(BACK)
            assert not set(NEW) & _columns() and len(_positive_columns()) == 19
            _migrate_to_latest()
            row = PlatformSettings.objects.get()
            # + 4.11a the two top-up initiation limits (31 -> 33; deliberate change, plan section 13.3)
            # + 4.7b1 AN-9 announcement_emails_per_minute (33 -> 34)
            assert {name: getattr(row, name) for name in NEW} == DEFAULTS and len(_positive_columns()) == 39
            # + 4.6c1 TM-9 the two team lookup limits (34 -> 36); 4.9b + 3 (36 -> 39)
    finally:
        _migrate_to_latest()
