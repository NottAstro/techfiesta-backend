# ruff: noqa: S101  (test assertions)
"""The configuration stamp and the settings-version foreign key convention (4.1 plan S-4, 3.6; FR-CFG-14/15
mechanism, Partial at slice close)."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction
from psycopg import sql

from apps.festival.models import (
    CHALLENGE_SETTING_FIELDS,
    COIN_SETTING_FIELDS,
    FESTIVAL_SETTING_FIELDS,
    SETTING_FIELDS,
    SIDEQUEST_SETTING_FIELDS,
    PlatformSettings,
    PlatformSettingsHistory,
)
from apps.festival.stamp import config_stamp
from tests.festival.fest_helpers import admin_client, configured

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

FOREIGN_KEY_VIOLATION = "23503"


@pytest.mark.srs("FR-CFG-14", "FR-CFG-15", scope="infrastructure")
def test_the_stamp_returns_the_version_and_the_values_from_one_read(django_assert_num_queries):
    client = admin_client()
    configured(client, {"signups_per_ip": 40, "festival_start_date": "2027-02-18", "city": "Pune"})
    with django_assert_num_queries(1):  # one statement: the version and the values cannot disagree
        stamp = config_stamp()
    row = PlatformSettings.objects.get()
    assert stamp.version == row.version == 2
    # Deliberate change (4.4a plan §12.2, LG-13): the stamp also carries the coin settings.
    # Deliberate change (4.8d LB-C1): the stamp also carries SIDEQUEST_SETTING_FIELDS.
    assert set(stamp.values) == (
        set(SETTING_FIELDS)
        | set(FESTIVAL_SETTING_FIELDS)
        | set(COIN_SETTING_FIELDS)
        | set(SIDEQUEST_SETTING_FIELDS)
        | set(CHALLENGE_SETTING_FIELDS)
    )
    assert stamp.values["signups_per_ip"] == 40
    assert stamp.values["festival_start_date"] == "2027-02-18"  # JSON-native (S-2)
    assert stamp.values["city"] == "Pune" and stamp.values["social_links"] == []


@pytest.mark.srs("FR-CFG-14", "FR-CFG-15", scope="infrastructure")
def test_every_settings_version_has_exactly_one_history_row():
    """S-4 invariant. Mutation: skip the history insert for a settings version."""
    client = admin_client()
    for n in range(1, 5):
        configured(client, {"signups_per_ip": 50 - n})
    current = PlatformSettings.objects.get().version
    versions = list(PlatformSettingsHistory.objects.order_by("version").values_list("version", flat=True))
    assert versions == list(range(1, current + 1))


@pytest.mark.srs("FR-CFG-14", "FR-CFG-15", scope="infrastructure")
def test_a_record_with_the_settings_version_foreign_key_checks_it_as_the_runtime_role(as_runtime_role):
    """C 4.1-5: the check works although the runtime role holds no UPDATE on the append-only history table
    (referential checks run as the referencing table's owner); an unknown version is refused."""
    from django.conf import settings

    role = sql.Identifier(settings.DB_RUNTIME_ROLE).as_string(connection.connection)
    with connection.cursor() as cursor:  # the owner creates a probe table with the S-4 convention
        cursor.execute(
            "CREATE TABLE tf_stamp_probe (id integer PRIMARY KEY, settings_version integer NOT NULL"
            " REFERENCES festival_platformsettingshistory (version) ON DELETE RESTRICT)"
        )
        cursor.execute(f"GRANT SELECT, INSERT ON tf_stamp_probe TO {role}")  # noqa: S608
    with as_runtime_role():
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO tf_stamp_probe (id, settings_version) VALUES (1, 1)")
        with pytest.raises(DatabaseError) as raised, transaction.atomic():
            connection.cursor().execute("INSERT INTO tf_stamp_probe (id, settings_version) VALUES (2, 999)")
        assert getattr(raised.value.__cause__, "sqlstate", None) == FOREIGN_KEY_VIOLATION
