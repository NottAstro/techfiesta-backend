# ruff: noqa: E501  (long lines in test data and SQL text)
"""CK-13 / A-M3: `registration_hold_minutes` goes through the 4.1 path (reason, history, `config.changed`), with
the range 5 to 1,440 in the service and the database."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings, PlatformSettingsHistory
from tests.festival.fest_helpers import admin_client, configure, refused

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-REG-13", "FR-CFG-12", scope="infrastructure")
def test_an_admin_sets_the_hold_with_a_reason_and_it_is_recorded():
    client = admin_client()
    assert client.get("/api/admin/config").json()["config"]["registration_hold_minutes"] == 20
    response = configure(client, {"registration_hold_minutes": 30}, reason="Slower payments")
    assert response.status_code == 200 and response.json()["config"]["registration_hold_minutes"] == 30
    assert PlatformSettings.objects.get().registration_hold_minutes == 30
    audit = AuditLog.objects.filter(action="config.changed", actor__isnull=False).get()
    assert {"field": "registration_hold_minutes", "before": 20, "after": 30} in audit.metadata["changes"]
    assert PlatformSettingsHistory.objects.latest("version").after["registration_hold_minutes"] == 30


@pytest.mark.parametrize("value", [0, 4, 1441, -5, True, 1.5, "20", None])
def test_values_outside_five_to_1440_are_refused_and_nothing_changes(value):
    client = admin_client()
    body = refused(configure(client, {"registration_hold_minutes": value}))
    assert "registration_hold_minutes" in body["errors"]
    assert PlatformSettings.objects.get().registration_hold_minutes == 20


def test_the_database_holds_the_same_range():
    for value in (4, 1441):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("UPDATE festival_platformsettings SET registration_hold_minutes = %s", [value])
    with connection.cursor() as cursor:
        cursor.execute("UPDATE festival_platformsettings SET registration_hold_minutes = 5")
        cursor.execute("UPDATE festival_platformsettings SET registration_hold_minutes = 1440")
