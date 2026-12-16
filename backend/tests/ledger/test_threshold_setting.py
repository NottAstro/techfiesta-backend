"""The manual-adjustment approval threshold setting (4.4b plan 3.4, 4; AJ-15; FR-CFG-12, 13, 15).

Whole coins from 0 to 10^9, or null (unset: every Coin Manager adjustment waits). It goes through the 4.1
configuration path: an Admin PATCH with a reason, a `config.changed` row with before and after, a history row.
A Coin Manager gets 403 (AT-RBAC-04 at infrastructure scope) and is never shown the value."""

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

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

KEY = "manual_adjustment_approval_threshold"


@pytest.mark.srs("FR-CFG-12", "FR-CFG-13", "FR-CFG-15", "AT-CFG-07", scope="infrastructure")
def test_an_admin_sets_the_threshold_with_a_reason_and_it_is_audited_and_versioned():
    client = admin_client()
    assert client.get(CONFIG).json()["config"][KEY] is None  # unset by default
    body = configured(client, {KEY: 250}, reason="Coin Manager limit for the festival")
    assert body["config"][KEY] == 250 and body["version"] == 2
    assert PlatformSettings.objects.get().manual_adjustment_approval_threshold == 250
    history = PlatformSettingsHistory.objects.get(version=2)
    assert (history.before[KEY], history.after[KEY]) == (None, 250)
    assert history.reason == "Coin Manager limit for the festival"
    (record,) = config_changes()
    assert record.reason == "Coin Manager limit for the festival"
    assert record.metadata["changes"] == [{"field": KEY, "before": None, "after": 250}]


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_zero_and_a_billion_and_null_are_accepted_in_turn():
    client = admin_client()
    for value in (0, 10**9, None, 7):
        assert configured(client, {KEY: value})["config"][KEY] == value
    assert PlatformSettings.objects.get().manual_adjustment_approval_threshold == 7


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
@pytest.mark.parametrize("bad", [-1, 10**9 + 1, True, "5", 1.5, [], {}])
def test_a_value_outside_the_range_or_not_a_whole_number_is_refused(bad):
    """Mutation (expected, not yet run): coercing a string or a float instead of refusing it stores 5 or 1,
    which fails the 400 expectation."""
    client = admin_client()
    configured(client, {KEY: 5}, reason="A starting value")
    body = refused(configure(client, {KEY: bad}))
    assert list(body["errors"]) == [KEY]
    assert PlatformSettings.objects.get().manual_adjustment_approval_threshold == 5
    assert PlatformSettings.objects.get().version == 2  # nothing was written


@pytest.mark.srs("AT-RBAC-04")
@pytest.mark.srs("FR-CFG-12", "AT-RBAC-04", scope="infrastructure")
def test_a_coin_manager_cannot_read_or_change_the_threshold():
    client = client_for(make_account(Role.COIN_MANAGER))
    assert client.get(CONFIG).status_code == 403
    response = send(client, "PATCH", CONFIG, {"version": 1, "reason": "Trying", KEY: 10**9})
    assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN"
    assert PlatformSettings.objects.get().manual_adjustment_approval_threshold is None
