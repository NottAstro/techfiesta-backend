"""The Admin's manual close of top-ups (4.11b2; FR-TOP-6c).

A switch in the 4.1 settings path, independent of the rate and of the (unbuilt) stock guard. While it is on,
no new top-up starts and no new payment attempt starts (adoption M-4: an unpaid top-up cannot be paid while
top-ups are closed). Money already on its way through a started payment is still credited (FR-TOP-9)."""

from __future__ import annotations

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.accounts.models import Role
from apps.festival.models import PlatformSettings, PlatformSettingsHistory
from apps.ledger.models import LedgerEntry
from apps.payments.adapters import fake
from apps.payments.models import Payment
from apps.topups.models import TopUp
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
from tests.ledger.helpers import all_immediate
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

CLOSED, RATE = "topup_closed", "topup_coins_per_rupee"


@pytest.mark.srs("FR-TOP-6c", scope="full")
def test_an_admin_closes_with_a_reason_the_rate_is_kept_and_it_is_audited():
    admin = admin_client()
    assert admin.get(CONFIG).json()["config"][CLOSED] is False  # open by default
    configured(admin, {RATE: 10})
    body = configured(admin, {CLOSED: True}, reason="Stock is running low")
    assert (body["config"][CLOSED], body["config"][RATE]) == (True, 10)
    history = PlatformSettingsHistory.objects.get(version=body["version"])
    assert (history.before[CLOSED], history.after[CLOSED]) == (False, True)
    record = list(config_changes())[-1]
    assert record.reason == "Stock is running low"
    assert record.metadata["changes"] == [{"field": CLOSED, "before": False, "after": True}]


@pytest.mark.srs("FR-TOP-6c", scope="full")
def test_while_closed_no_top_up_starts_and_reopening_needs_no_new_rate():
    admin = admin_client()
    configured(admin, {RATE: 10})
    client = tw.signed_in()
    body = tw.body_for(client, 10000)  # what the participant was shown while open
    configured(admin, {CLOSED: True})
    shown = tw.terms_of(client)
    assert (shown["open"], shown["closed_reason"]) == (False, "CLOSED_BY_ADMIN")
    assert shown["rate"] == {"rupees": 1, "coins": 10}
    response = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
    assert refused(response, 409)["errors"] == {"topups": "Top-ups are closed."}
    assert not TopUp.objects.exists() and not LedgerEntry.objects.exists()
    configured(admin, {CLOSED: False})
    assert tw.initiate(client, 10000).status_code == 201


@pytest.mark.srs("FR-TOP-6c", scope="full")
def test_a_replay_of_a_top_up_started_before_the_close_still_answers_with_it():
    tw.open_topups(10)
    client = tw.signed_in()
    body, key = tw.body_for(client, 10000), tw.new_key()
    first = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == 201
    tw.set_settings(topup_closed=True)
    again = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=key)
    assert again.json()["topup"]["id"] == first.json()["topup"]["id"] and TopUp.objects.count() == 1


@pytest.mark.srs("FR-TOP-6c", scope="full")
def test_an_unpaid_top_up_cannot_start_a_payment_while_closed_and_can_after_reopening():
    tw.open_topups(10)
    client = tw.signed_in()
    ref = tw.started(client, 10000)["id"]
    tw.set_settings(topup_closed=True)
    refused(tw.pay(client, ref), 409, "RESERVATION_EXPIRED")
    assert tw.topup(ref).state == "AWAITING_PAYMENT"  # the close resolves nothing
    tw.set_settings(topup_closed=False)
    assert tw.pay(client, ref).status_code == 201


@pytest.mark.srs("FR-TOP-6c", scope="full")
def test_a_payment_started_before_the_close_is_still_credited():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    ref = tw.started(client, 10000)["id"]
    payment = tw.paying(client, ref)
    tw.set_settings(topup_closed=True)
    tw.capture(payment)
    assert tw.topup(ref).state == "CREDITED" and tw.balance_of(account) == 1000


@pytest.mark.srs("FR-TOP-6c", scope="full")
@pytest.mark.parametrize("role", [Role.COIN_MANAGER, Role.EVENT_COORDINATOR, Role.PARTICIPANT])
def test_only_an_admin_may_close_or_reopen(role):
    client = client_for(make_account(role))
    response = send(client, "PATCH", CONFIG, {"version": 1, "reason": "Trying", CLOSED: True})
    assert response.status_code == 403, response.content
    assert PlatformSettings.objects.get().topup_closed is False


@pytest.mark.srs("FR-TOP-6c", scope="full")
@pytest.mark.parametrize("bad", [None, "true", 1, 0])
def test_only_true_or_false_is_accepted_and_a_reason_is_required(bad):
    admin = admin_client()
    assert CLOSED in refused(configure(admin, {CLOSED: bad}))["errors"]
    response = send(admin, "PATCH", CONFIG, {"version": 1, "reason": " ", CLOSED: True})
    assert "reason" in refused(response)["errors"]
    assert PlatformSettings.objects.get().version == 1


def _closed_column() -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'festival_platformsettings' "
            "AND column_name = 'topup_closed'"
        )
        return cursor.fetchone()[0]


@pytest.mark.srs("FR-TOP-6c", "infrastructure", scope="infrastructure")
def test_the_migration_reverses_while_open_refuses_while_closed_and_reapplies_open():
    """TD-42: unapplying while closed would reopen sales without an Admin."""
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        tw.set_settings(topup_closed=True)
        with pytest.raises(RuntimeError, match="top-ups are closed"):
            executor.migrate([("festival", "0013_leaderboard_name_display")])
        assert _closed_column() == 1
        tw.set_settings(topup_closed=False)
        executor.loader.build_graph()
        executor.migrate([("festival", "0013_leaderboard_name_display")])
        assert _closed_column() == 0
    finally:
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
    assert PlatformSettings.objects.get().topup_closed is False


@pytest.mark.srs("FR-TOP-6c", scope="full")
def test_a_retry_after_the_close_opens_no_gateway_order_for_a_payment_left_without_one(monkeypatch):
    """MEDIUM-1: the gateway failed, so the payment is INITIATED with no order; the same key resumes it."""
    tw.open_topups(10)
    client = tw.signed_in()
    ref, key = tw.started(client, 10000)["id"], tw.new_key()
    monkeypatch.setitem(fake.FAILURES, "create_order", 1)
    assert tw.pay(client, ref, key=key).status_code == 503
    stranded = Payment.objects.get()
    assert (stranded.state, stranded.gateway_order_id) == ("INITIATED", None)

    tw.set_settings(topup_closed=True)
    refused(tw.pay(client, ref, key=key), 409, "RESERVATION_EXPIRED")
    stranded.refresh_from_db()
    assert (stranded.state, stranded.terminal_reason, stranded.gateway_order_id) == (
        "CANCELLED",
        "SUPERSEDED",
        None,
    )
    assert tw.topup(ref).state == "AWAITING_PAYMENT"  # the close resolves nothing
    again = tw.pay(client, ref, key=key)  # the key now replays the cancelled payment
    assert again.json()["payment"]["state"] == "CANCELLED"

    tw.set_settings(topup_closed=False)
    assert tw.pay(client, ref).status_code == 201
