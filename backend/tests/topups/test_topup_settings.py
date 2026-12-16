"""The top-up settings (plan 4, 11; TU-4, TU-6, TU-15; FR-TOP-1, 2, 4, 6; FR-CFG-12, 13, 15).

Rate, minimum and maximum go through the 4.1 path: an Admin PATCH with a reason, a `config.changed` row with
before and after, a history row. Nothing is seeded: the rate and both limits are null (top-ups closed, no
minimum, no maximum). A Coin Manager gets 403 (§2.4 "Set conversion rate / expiry / caps": Admin only)."""

from __future__ import annotations

import pytest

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
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

RATE, LOW, HIGH = "topup_coins_per_rupee", "topup_min_amount_paise", "topup_max_total_paise"
PER, WINDOW = "topup_initiations_per_participant", "topup_initiation_window_minutes"


@pytest.mark.srs("FR-TOP-2")
@pytest.mark.srs("FR-TOP-1", "FR-TOP-2", "FR-CFG-12", scope="infrastructure")
def test_nothing_is_seeded_the_rate_and_limits_are_unset_and_the_limiter_has_defaults():
    row = PlatformSettings.objects.get()
    assert (row.topup_coins_per_rupee, row.topup_min_amount_paise, row.topup_max_total_paise) == (
        None,
        None,
        None,
    )
    assert (row.topup_initiations_per_participant, row.topup_initiation_window_minutes) == (10, 60)
    config = admin_client().get(CONFIG).json()["config"]
    assert (config[RATE], config[LOW], config[HIGH], config[PER], config[WINDOW]) == (
        None,
        None,
        None,
        10,
        60,
    )


@pytest.mark.srs("FR-TOP-1")
@pytest.mark.srs("FR-TOP-1", "FR-TOP-4", "FR-CFG-13", "FR-CFG-15", "AT-CFG-07", scope="infrastructure")
def test_an_admin_sets_the_rate_with_a_reason_and_it_is_audited_and_versioned():
    client = admin_client()
    body = configured(client, {RATE: 10}, reason="Launch rate")
    assert body["config"][RATE] == 10 and body["version"] == 2
    history = PlatformSettingsHistory.objects.get(version=2)
    assert (history.before[RATE], history.after[RATE]) == (None, 10) and history.reason == "Launch rate"
    (record,) = config_changes()
    assert record.reason == "Launch rate"
    assert record.metadata["changes"] == [{"field": RATE, "before": None, "after": 10}]


@pytest.mark.srs("FR-TOP-6", "FR-CFG-12", scope="infrastructure")
def test_the_minimum_and_the_maximum_and_the_two_limits_are_set_and_cleared():
    client = admin_client()
    changes = {LOW: 10000, HIGH: 500000, PER: 3, WINDOW: 30}
    body = configured(client, changes)["config"]
    assert (body[LOW], body[HIGH], body[PER], body[WINDOW]) == (10000, 500000, 3, 30)
    cleared = configured(client, {LOW: None, HIGH: None})["config"]
    assert (cleared[LOW], cleared[HIGH]) == (None, None)


@pytest.mark.srs("FR-TOP-1", "FR-TOP-6", scope="infrastructure")
@pytest.mark.parametrize(
    ("field", "bad"),
    [
        (RATE, 0),
        (RATE, 10001),
        (RATE, -1),
        (RATE, True),
        (RATE, "10"),
        (RATE, 1.5),
        (RATE, []),
        (LOW, 50),
        (LOW, 150),  # not whole rupees
        (LOW, 10**9 + 100),
        (LOW, True),
        (LOW, "100"),
        (LOW, 100.0),
        (HIGH, 99),
        (HIGH, 12345),
        (HIGH, -100),
        (PER, 0),
        (PER, 100_001),
        (WINDOW, 0),
        (WINDOW, True),
    ],
)
def test_a_value_out_of_range_or_not_a_whole_number_is_refused_and_nothing_changes(field, bad):
    """Mutation (expected, not yet run): coercing a string or a float instead of refusing it stores a value,
    which fails the 400 expectation; removing a range check lets 0 or 10001 through."""
    client = admin_client()
    body = refused(configure(client, {field: bad}))
    assert field in body["errors"], body
    row = PlatformSettings.objects.get()
    assert row.version == 1 and getattr(row, field) in (None, 10, 60)


@pytest.mark.srs("FR-TOP-6", scope="infrastructure")
def test_a_minimum_above_the_maximum_is_refused_on_the_minimum_field():
    client = admin_client()
    body = refused(configure(client, {LOW: 500000, HIGH: 100000}))
    assert LOW in body["errors"]
    configured(client, {HIGH: 100000})
    assert LOW in refused(configure(client, {LOW: 200000}))["errors"]  # against the stored maximum


@pytest.mark.srs("AT-RBAC-04")
@pytest.mark.srs("FR-TOP-6", "AT-RBAC-04", scope="infrastructure")
def test_a_coin_manager_cannot_set_any_top_up_field():
    manager = client_for(make_account(Role.COIN_MANAGER))
    for field, value in ((RATE, 10), (LOW, 100), (HIGH, 10000), (PER, 5), (WINDOW, 5)):
        response = send(manager, "PATCH", CONFIG, {"version": 1, "reason": "Trying", field: value})
        assert response.status_code == 403, (field, response.content)
    assert PlatformSettings.objects.get().version == 1


@pytest.mark.srs("FR-TOP-6", scope="infrastructure")
def test_the_minimum_is_enforced_at_initiation():
    tw.open_topups(10, topup_min_amount_paise=10000)
    client = tw.signed_in()
    refused(tw.initiate(client, 5000))
    assert tw.initiate(client, 10000).status_code == 201
