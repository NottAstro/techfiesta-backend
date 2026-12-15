# ruff: noqa: E501, S101
"""AT-TOP-09 & FR-TOP-16: shortfall clamping and preserved holds on top-up reversal (slice 4.11a2 §C.4, §C.6)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.ledger.models import Hold, LedgerEntry
from apps.ledger.types import EntryType
from apps.topups.models import TopUp
from tests.festival.fest_helpers import client_for, make_account
from tests.ledger.helpers import state_of
from tests.payments.helpers import deliver
from tests.redemption.world import (
    http as red_http,
)
from tests.redemption.world import (
    make_allocation,
    make_item,
    make_vendor,
    tokens,
)
from tests.redemption.world import (
    new_key as red_key,
)
from tests.redemption.world import (
    send as red_send,
)
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-TOP-09", "FR-TOP-16")
def test_AT_TOP_09_partial_spend_clamps_reversal_records_shortfall_and_preserves_holds():
    # Credit 500 coins via real top-up initiation + payment + capture
    tw.open_topups(10)
    participant = tw.participant()
    p_client = tw.signed_in(participant)
    shown = tw.started(p_client, 5000)  # 50 rupees * 10 = 500 coins
    payment = tw.paying(p_client, shown["id"])
    assert deliver(payment).status_code == 200
    topup = TopUp.objects.get(ref=shown["id"])
    credit_entry = LedgerEntry.objects.get(pk=topup.credit_entry_id)
    assert credit_entry.amount == 500 and tw.balance_of(participant) == 500

    # Set up stall with a 400-coin item (confirmed spend) and a 50-coin item (pending hold)
    admin_acc = make_account(Role.ADMIN)
    vendor = make_vendor()
    item_spend = make_item(
        "PLATFORM", 0, price_coins=350, created_by=admin_acc, stock_total=0, stock_remaining=0
    )
    item_hold = make_item(
        "PLATFORM", 0, price_coins=50, created_by=admin_acc, stock_total=0, stock_remaining=0
    )
    make_allocation(item_spend, vendor, stock_total=0, stock_remaining=0)
    make_allocation(item_hold, vendor, stock_total=0, stock_remaining=0)

    from apps.redemption.services import inventory

    for it in (item_spend, item_hold):
        inventory.adjust_stock(
            actor_id=admin_acc.pk,
            item_ref=it.ref,
            data={"kind": "RESTOCK", "quantity": 5, "reason": "Test stock"},
            request_key=red_key(),
            correlation_id=tw.topup(shown["id"]).correlation_id,
        )

    stall_client = red_http(vendor.account)
    p_red = red_http(participant)
    payload = tokens.sign(vendor.qr_token)

    # Start and confirm 350-coin redemption -> confirmed spends 350, leaving 150
    r_start = red_send(
        p_red, "POST", "/api/redemptions", {"token": payload, "item": item_spend.ref}, key=red_key()
    )
    assert r_start.status_code == 201, r_start.content
    r_done = red_send(
        stall_client,
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": r_start.json()["redemption"]["ref"]},
        key=red_key(),
    )
    assert r_done.status_code == 200, r_done.content

    # Start a 50-coin pending redemption -> held=50, available=100, confirmed=150
    r_hold = red_send(
        p_red, "POST", "/api/redemptions", {"token": payload, "item": item_hold.ref}, key=red_key()
    )
    assert r_hold.status_code == 201, r_hold.content
    confirmed_before, held_before, _ = state_of(participant)
    assert (confirmed_before, held_before, confirmed_before - held_before) == (150, 50, 100)

    # Admin reverses the 500-coin top-up: recovers 100 available coins, records shortfall 400, leaves hold untouched
    admin_client = client_for(admin_acc)
    rev_resp = tw.post(
        admin_client,
        "/api/admin/coins/reversals",
        {
            "transaction_id": credit_entry.ref,
            "reason": "Gateway chargeback after partial spend",
            "gateway_reason": "CHARGEBACK",
            "evidence_payment": payment.ref,
        },
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    assert rev_resp.status_code == 201, rev_resp.content
    rev_req = rev_resp.json()["request"]
    assert rev_req["state"] == "APPLIED"
    assert rev_req["shortfall"] == 400

    rev_entry = LedgerEntry.objects.get(ref=rev_req["transaction_id"])
    assert rev_entry.type == EntryType.TOPUP_REVERSAL.value
    assert rev_entry.amount == 500
    assert rev_entry.balance_effect == -100
    assert rev_entry.shortfall == 400

    confirmed_after, held_after, _ = state_of(participant)
    assert confirmed_after == 50  # covers the untouched 50-coin pending hold; available == 0 (never negative)
    assert held_after == 50
    assert Hold.objects.filter(participant=participant, resolved_at__isnull=True).count() == 1

    # Exceptions list ?exception=SHORTFALL reports recovered and shortfall
    listed = admin_client.get("/api/admin/topups?exception=SHORTFALL")
    assert listed.status_code == 200, listed.content
    rows = listed.json()["results"]
    assert len(rows) == 1
    assert rows[0]["ref"] == topup.ref
    assert rows[0]["exceptions"] == ["REVERSED", "SHORTFALL"]
    assert rows[0]["reversal"] == {
        "ref": rev_req["id"],
        "state": "APPLIED",
        "amount": 500,
        "recovered": 100,
        "shortfall": 400,
    }
