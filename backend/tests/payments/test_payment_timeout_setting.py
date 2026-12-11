"""PY-18 / FR-CFG-12 ("Payment pending timeout"), FR-CFG-14, FR-CFG-15: an Admin-configurable timeout
through the
4.1 path (reason, history, `config.changed`); its version is stored on each payment."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from apps.accounts.models import Role
from apps.festival.models import PlatformSettings, PlatformSettingsHistory
from tests.festival.fest_helpers import (
    CONFIG,
    admin_client,
    client_for,
    config_changes,
    configure,
    configured,
    make_account,
    refused,
    send,
)
from tests.payments import stub
from tests.payments.helpers import payer, signed_in, started

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
FIELD = "payment_pending_timeout_minutes"


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_the_default_is_30_and_an_admin_changes_it_with_a_reason_a_history_row_and_an_audit_record():
    client = admin_client()
    assert client.get(CONFIG).json()["config"][FIELD] == 30
    body = configured(client, {FIELD: 45}, reason="Slower campus bank gateway")
    assert body["config"][FIELD] == 45
    history = PlatformSettingsHistory.objects.latest("version")
    assert (
        history.before[FIELD] == 30
        and history.after[FIELD] == 45
        and history.reason == "Slower campus bank gateway"
    )
    [record] = config_changes()
    assert record.metadata["changes"] == [{"field": FIELD, "before": 30, "after": 45}]


@pytest.mark.srs("infrastructure", scope="infrastructure")
@pytest.mark.parametrize("value", [4, 0, -1, 1441, 10**9, True, "30", 30.5, None, [30]])
def test_values_outside_5_to_1440_or_not_a_whole_number_are_refused_and_change_nothing(value):
    client = admin_client()
    body = refused(configure(client, {FIELD: value}))
    assert FIELD in body["errors"]
    assert PlatformSettings.objects.get(pk=1).payment_pending_timeout_minutes == 30
    assert (
        configure(client, {FIELD: 5}).status_code == 200
        and configure(client, {FIELD: 1440}).status_code == 200
    )


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_a_coin_manager_cannot_change_it():
    coin_manager = client_for(make_account(Role.COIN_MANAGER))
    refused(send(coin_manager, "PATCH", CONFIG, {"version": 1, "reason": "x", FIELD: 45}), 403, "FORBIDDEN")
    assert PlatformSettings.objects.get(pk=1).payment_pending_timeout_minutes == 30


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_the_database_range_check_refuses_a_value_the_service_never_sees():
    with pytest.raises(DatabaseError) as raised, transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE festival_platformsettings SET payment_pending_timeout_minutes = 4 WHERE id = 1"
            )
    assert raised.value.__cause__.diag.constraint_name == "festival_ps_payment_timeout_range"
    with pytest.raises(DatabaseError) as raised, transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE festival_platformsettings SET payment_pending_timeout_minutes = 0 WHERE id = 1"
            )
    assert raised.value.__cause__.diag.constraint_name in (
        "festival_ps_payment_timeout_range",
        "festival_ps_values_positive",
    )


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_each_payment_stores_the_settings_version_it_was_created_under(probe):
    admin = admin_client()
    configured(admin, {FIELD: 20}, reason="Shorter")
    version = PlatformSettings.objects.get(pk=1).version
    account = payer()
    payment = started(signed_in(account), stub.make_target(account.pk))
    assert payment.settings_version_id == version
