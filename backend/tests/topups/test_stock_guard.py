"""The stock-aware top-up guard (4.11b2; FR-TOP-6b; AT-TOP-16, AT-TOP-17).

The guard is a margin in coins on `PlatformSettings`, null (off) unless an Admin sets one (ED-C23: no value is
supplied, so nothing is seeded). Sales close while spendable coins minus the coin value of free stock reaches
the margin, with the figures of the FR-TOP-6a circulation report. Nothing is stored when it trips. A top-up
already started can still be paid. Every margin here is a made-up test value."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from apps.accounts.models import Role
from apps.analytics.reports import circulation
from apps.festival.models import PlatformSettings, PlatformSettingsHistory
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from apps.payments.adapters import fake
from apps.payments.models import Payment
from apps.topups import availability
from apps.topups.models import TopUp
from tests.analytics.world import admin_api, fetch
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
from tests.ledger.helpers import all_immediate, credit, hold, make_participant
from tests.redemption.world import make_allocation, make_item, make_vendor
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

MARGIN = "topup_stock_guard_margin_coins"
STATUS = "/api/admin/topups/availability"


def circulating(coins: int = 1000):
    """A participant holding `coins`."""
    holder = make_participant()
    credit(holder, coins, EntryType.REGISTRATION_REWARD)
    return holder


def stock(units: int, price: int):
    return make_item("PLATFORM", units, price_coins=price)


def short_by_400() -> None:
    """1,000 spendable coins against 600 coins of free stock: an excess of 400."""
    circulating(1000)
    stock(10, 60)


def open_shop(margin: int | None) -> None:
    tw.open_topups(10, **{MARGIN: margin})


def shown_to_admin(client=None) -> dict:
    response = (client or admin_client()).get(STATUS)
    assert response.status_code == 200, response.content
    return response.json()["topups"]


# --- the formula ------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-16", scope="infrastructure")
@pytest.mark.parametrize(
    ("margin", "spendable", "stock_value", "closes"),
    [
        (400, 999, 600, False),  # one coin short of the margin
        (400, 1000, 600, True),  # exactly the margin
        (400, 1001, 600, True),
        (0, 599, 600, False),
        (0, 600, 600, True),  # a margin of 0 closes once coins equal the stock value
        (1, 600, 600, False),
        (1, 0, 0, False),
        (1000, 1000, 0, True),  # no stock entered
        (100, 500, 900, False),  # more stock than coins
    ],
)
def test_the_formula_at_its_boundaries(margin, spendable, stock_value, closes):
    assert (
        availability.guard_closes(margin=margin, spendable=spendable, stock_value=stock_value) is closes
    )


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-17", scope="infrastructure")
def test_without_a_margin_the_guard_never_closes():
    assert availability.guard_closes(margin=None, spendable=10**9, stock_value=0) is False


# --- AT-TOP-17: the default -------------------------------------------------------------------------------


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-17", scope="full")
def test_the_guard_is_off_by_default_and_sales_are_unchanged(monkeypatch):
    admin = admin_client()
    assert admin.get(CONFIG).json()["config"][MARGIN] is None
    circulating(1_000_000)  # far more coins than the stock (none at all) is worth
    tw.open_topups(10)

    def never(*args, **kwargs):
        raise AssertionError("an unset guard must read no figures")

    monkeypatch.setattr(circulation, "stock_guard_figures", never)
    client = tw.signed_in()
    shown = tw.terms_of(client)
    assert (shown["open"], shown["closed_reason"]) == (True, None)
    ref = tw.started(client, 10000)["id"]
    assert tw.pay(client, ref).status_code == 201


# --- AT-TOP-16: the guard closes and reopens --------------------------------------------------------------


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-16", scope="full")
def test_crossing_the_margin_closes_top_ups_and_writes_nothing():
    short_by_400()
    open_shop(401)
    client = tw.signed_in()
    body = tw.body_for(client, 10000)
    assert tw.terms_of(client)["open"] is True

    circulating(1)  # the excess is now 401
    before = LedgerEntry.objects.count()
    shown = tw.terms_of(client)
    assert (shown["open"], shown["closed_reason"]) == (False, "CLOSED")
    assert shown["rate"] == {"rupees": 1, "coins": 10}
    response = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
    assert refused(response, 409)["errors"] == {"topups": "Top-ups are closed."}
    assert not TopUp.objects.exists() and LedgerEntry.objects.count() == before


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-16", scope="full")
def test_it_reopens_as_soon_as_the_condition_clears_and_stores_nothing():
    short_by_400()
    open_shop(400)
    client = tw.signed_in()
    assert tw.terms_of(client)["open"] is False
    version = PlatformSettings.objects.get().version
    stock(1, 1)  # one coin of new stock: the excess is 399
    assert tw.terms_of(client)["open"] is True
    assert tw.initiate(client, 10000).status_code == 201
    assert PlatformSettings.objects.get().version == version


@pytest.mark.srs("FR-TOP-6b", "FR-TOP-6a", "AT-TOP-16", scope="full")
def test_the_figures_are_those_of_the_circulation_report():
    """Held coins are not in circulation; per-vendor stock counts only in active allocations."""
    holder = circulating(1000)
    hold(holder, 300)
    stock(10, 20)
    vendor_stock = make_item("PER_VENDOR", 10, price_coins=5)
    make_allocation(vendor_stock, make_vendor())
    make_allocation(vendor_stock, make_vendor(), active=False)
    report = fetch(admin_api(), "circulation")
    assert (report["spendable"], report["inventory_value"]) == (700, 225)
    assert circulation.stock_guard_figures() == (report["spendable"], report["inventory_value"])

    open_shop(475)
    assert shown_to_admin()["closed_reason"] == "STOCK_GUARD"
    open_shop(476)
    assert shown_to_admin()["closed_reason"] is None


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-16", scope="full")
def test_the_admin_sees_the_reason_and_the_figures():
    short_by_400()
    open_shop(400)
    assert shown_to_admin() == {
        "open": False,
        "closed_reason": "STOCK_GUARD",
        "stock_guard": {"margin_coins": 400, "spendable_coins": 1000, "stock_value_coins": 600},
    }
    open_shop(None)
    assert shown_to_admin() == {
        "open": True,
        "closed_reason": None,
        "stock_guard": {"margin_coins": None, "spendable_coins": 1000, "stock_value_coins": 600},
    }


@pytest.mark.srs("FR-TOP-6b", "FR-TOP-6c", scope="infrastructure")
def test_a_manual_close_is_named_before_the_guard():
    short_by_400()
    tw.open_topups(10, **{MARGIN: 1, "topup_closed": True})
    assert shown_to_admin()["closed_reason"] == "CLOSED_BY_ADMIN"
    assert tw.terms_of(tw.signed_in())["closed_reason"] == "CLOSED_BY_ADMIN"  # unchanged by this slice


@pytest.mark.srs("FR-TOP-6b", scope="infrastructure")
@pytest.mark.parametrize(
    "role", [Role.COIN_MANAGER, Role.EVENT_COORDINATOR, Role.VENDOR, Role.PARTICIPANT]
)
def test_only_an_admin_reads_the_admin_status(role):
    assert client_for(make_account(role)).get(STATUS).status_code == 403


# --- a top-up already started -----------------------------------------------------------------------------


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-16", scope="full")
def test_a_top_up_started_before_the_guard_closed_can_still_be_paid_and_is_credited():
    circulating(1000)
    open_shop(1001)
    account = tw.participant()
    client = tw.signed_in(account)
    body, key = tw.body_for(client, 10000), tw.new_key()
    ref = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=key).json()["topup"]["id"]
    circulating(1)
    assert tw.terms_of(client)["open"] is False

    again = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=key)
    assert again.json()["topup"]["id"] == ref  # the replay still answers
    tw.capture(tw.paying(client, ref))
    assert tw.topup(ref).state == "CREDITED" and tw.balance_of(account) == 1000


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-16", scope="full")
def test_a_payment_left_without_a_gateway_order_is_resumed_while_the_guard_is_closed(monkeypatch):
    open_shop(1)
    client = tw.signed_in()
    ref, key = tw.started(client, 10000)["id"], tw.new_key()
    monkeypatch.setitem(fake.FAILURES, "create_order", 1)
    assert tw.pay(client, ref, key=key).status_code == 503
    circulating(1000)
    assert tw.pay(client, ref, key=key).status_code == 201
    assert Payment.objects.get().gateway_order_id is not None


# --- the setting ------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-TOP-6b", "FR-CFG-13", scope="full")
def test_an_admin_sets_and_clears_the_margin_with_a_reason_and_it_is_audited():
    admin = admin_client()
    body = configured(admin, {MARGIN: 250}, reason="Stock check")
    assert body["config"][MARGIN] == 250
    history = PlatformSettingsHistory.objects.get(version=body["version"])
    assert (history.before[MARGIN], history.after[MARGIN]) == (None, 250)
    record = list(config_changes())[-1]
    assert record.reason == "Stock check"
    assert record.metadata["changes"] == [{"field": MARGIN, "before": None, "after": 250}]
    assert configured(admin, {MARGIN: 0})["config"][MARGIN] == 0  # a set value, not "off"
    assert configured(admin, {MARGIN: None})["config"][MARGIN] is None


@pytest.mark.srs("FR-TOP-6b", scope="full")
@pytest.mark.parametrize("bad", [True, "5", 1.5, -1, 1_000_000_001])
def test_only_a_whole_number_of_coins_or_null_is_accepted(bad):
    admin = admin_client()
    assert MARGIN in refused(configure(admin, {MARGIN: bad}))["errors"]
    assert PlatformSettings.objects.get().topup_stock_guard_margin_coins is None


@pytest.mark.srs("FR-TOP-6b", scope="full")
def test_a_reason_is_required():
    response = send(admin_client(), "PATCH", CONFIG, {"version": 1, "reason": " ", MARGIN: 5})
    assert "reason" in refused(response)["errors"]


@pytest.mark.srs("FR-TOP-6b", scope="full")
@pytest.mark.parametrize("role", [Role.COIN_MANAGER, Role.EVENT_COORDINATOR, Role.PARTICIPANT])
def test_only_an_admin_may_set_the_margin(role):
    response = send(
        client_for(make_account(role)), "PATCH", CONFIG, {"version": 1, "reason": "Trying", MARGIN: 5}
    )
    assert response.status_code == 403, response.content
    assert PlatformSettings.objects.get().topup_stock_guard_margin_coins is None


@pytest.mark.srs("infrastructure", scope="infrastructure")
@pytest.mark.parametrize("bad", [-1, 1_000_000_001])
def test_the_database_holds_the_range(bad):
    with pytest.raises(IntegrityError), transaction.atomic():
        tw.set_settings(**{MARGIN: bad})


def _margin_column() -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'festival_platformsettings' "
            "AND column_name = %s",
            [MARGIN],
        )
        return cursor.fetchone()[0]


@pytest.mark.srs("FR-TOP-6b", "infrastructure", scope="infrastructure")
def test_the_migration_reverses_while_off_refuses_while_set_and_reapplies_off():
    """TD-42: unapplying while a margin is set would switch the guard off without an Admin."""
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        tw.set_settings(**{MARGIN: 0})
        with pytest.raises(RuntimeError, match="stock guard is set"):
            executor.migrate([("festival", "0015_challenge_settings")])
        assert _margin_column() == 1
        tw.set_settings(**{MARGIN: None})
        executor.loader.build_graph()
        executor.migrate([("festival", "0015_challenge_settings")])
        assert _margin_column() == 0
    finally:
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
    assert PlatformSettings.objects.get().topup_stock_guard_margin_coins is None
