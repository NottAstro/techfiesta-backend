"""The coin settings through `PATCH /api/admin/config` (4.4a plan sections 7, 8, 10, LG-13; AT-TOP-11c, 11e,
AT-RBAC-05, FR-TOP-17, 19b, 20, 20a, 20b; AT-RBAC-04 and 12 as infrastructure). A reason is required, the
change
is audited with before and after values, a stale version answers 409, and only an Admin may write."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.festival import registry
from apps.festival.models import PlatformSettings, PlatformSettingsHistory
from apps.ledger.errors import LedgerRefusal, Refusal
from apps.ledger.types import HoldKind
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
from tests.ledger.helpers import credit, hold, make_participant

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-TOP-20", "FR-TOP-20b", "AT-TOP-11c")
@pytest.mark.srs("FR-TOP-17", "FR-CFG-12", "FR-CFG-15", scope="infrastructure")
def test_the_admin_sets_and_clears_the_expiry_and_the_hold_minutes_with_an_audited_before_and_after():
    client = admin_client()
    body = client.get(CONFIG).json()
    assert body["config"]["coin_expiry_at"] is None and body["config"]["redemption_hold_expiry_minutes"] == 10
    instant = (timezone.now() + timedelta(days=30)).replace(microsecond=0)
    done = configured(
        client,
        {"coin_expiry_at": instant.isoformat(), "redemption_hold_expiry_minutes": 30},
        reason="Coins stop after the festival",
    )
    shown = registry.to_json("coin_expiry_at", instant)
    assert done["config"]["coin_expiry_at"] == shown and shown.endswith("+05:30")
    assert done["config"]["redemption_hold_expiry_minutes"] == 30 and done["version"] == 2
    record = config_changes().last()
    assert record.reason == "Coins stop after the festival"
    assert record.metadata["changes"] == [
        {"field": "redemption_hold_expiry_minutes", "before": 10, "after": 30},
        {"field": "coin_expiry_at", "before": None, "after": shown},
    ]
    history = PlatformSettingsHistory.objects.get(version=2)
    assert history.after["coin_expiry_at"] == shown and history.before["coin_expiry_at"] is None
    same_instant_other_offset = instant.astimezone(timezone.get_fixed_timezone(0)).isoformat()
    refused(configure(client, {"coin_expiry_at": same_instant_other_offset}, reason="No change"))  # SD-43
    cleared = configured(client, {"coin_expiry_at": None}, reason="No expiry yet")
    assert (
        cleared["config"]["coin_expiry_at"] is None and PlatformSettings.objects.get().coin_expiry_at is None
    )


@pytest.mark.srs("FR-TOP-20b", "FR-AUD-2", "AT-TOP-11c")
def test_a_missing_reason_and_a_stale_version_are_refused_and_write_nothing():
    client = admin_client()
    body = {"version": 1, "coin_expiry_at": "2030-01-01T10:00:00+05:30"}
    assert refused(send(client, "PATCH", CONFIG, body))["errors"].keys() >= {"reason"}
    stale = send(client, "PATCH", CONFIG, {**body, "reason": "Late", "version": 9})
    assert refused(stale, 409)["errors"] == {"version": "The current version is 1."}  # SD-46
    assert (
        PlatformSettings.objects.get().version == 1 and PlatformSettings.objects.get().coin_expiry_at is None
    )


@pytest.mark.srs("AT-TOP-11c", "FR-TOP-19c", "FR-TOP-20")
def test_a_closed_cut_off_extended_by_the_admin_allows_spending_again():
    """Mutation (expected, not yet run): an engine that caches the setting still refuses after the PATCH."""
    admin, a = admin_client(), make_participant()
    credit(a, 50)
    past = (timezone.now() - timedelta(days=1)).isoformat()
    configured(admin, {"coin_expiry_at": past}, reason="Close spending")
    with pytest.raises(LedgerRefusal) as closed:
        hold(a, 5, HoldKind.REDEMPTION)
    assert closed.value.reason == Refusal.COIN_SPENDING_CLOSED
    configured(admin, {"coin_expiry_at": (timezone.now() + timedelta(days=2)).isoformat()}, reason="Extended")
    assert hold(a, 5, HoldKind.REDEMPTION).amount == 5


@pytest.mark.srs("AT-RBAC-04")
@pytest.mark.srs("AT-TOP-11e", "AT-RBAC-05", "FR-TOP-20a")
@pytest.mark.srs("AT-RBAC-04", "AT-RBAC-12", scope="infrastructure")
@pytest.mark.parametrize(
    "role",
    [
        Role.COIN_MANAGER,
        Role.VOLUNTEER,
        Role.SIDEQUEST_MANAGER,
        Role.EVENT_COORDINATOR,
        Role.VENDOR,
        Role.PARTICIPANT,
    ],
)
def test_every_non_admin_role_is_refused_on_each_coin_field_and_nothing_is_written(role):
    client = client_for(make_account(role))
    for field, value in (
        ("coin_expiry_at", "2030-01-01T10:00:00+05:30"),
        ("redemption_hold_expiry_minutes", 5),
    ):
        refused(
            send(client, "PATCH", CONFIG, {"version": 1, "reason": "Trying", field: value}), 403, "FORBIDDEN"
        )
    row = PlatformSettings.objects.get()
    assert (row.version, row.coin_expiry_at, row.redemption_hold_expiry_minutes) == (1, None, 10)


@pytest.mark.srs("FR-TOP-17", "FR-TOP-19b", scope="infrastructure")
def test_the_admin_can_set_the_expiry_to_the_festival_end_instant_and_no_default_exists():
    client = admin_client()
    assert PlatformSettings.objects.get().coin_expiry_at is None  # no default (FR-TOP-19b)
    configured(
        client, {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-21"}, reason="Dates"
    )
    end_of_day = "2027-02-21T23:59:00+05:30"
    done = configured(client, {"coin_expiry_at": end_of_day}, reason="Expire with the festival")
    assert done["config"]["coin_expiry_at"] == end_of_day
