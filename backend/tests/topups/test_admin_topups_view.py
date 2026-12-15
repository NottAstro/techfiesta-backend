# ruff: noqa: E501, S101
"""Admin & Coin Manager top-up exceptions view tests (slice 4.11a2 §C.3, §C.6, X-9)."""

from __future__ import annotations

import uuid

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.ledger.models import LedgerEntry
from apps.payments.models import Payment, WebhookReceipt
from apps.topups.models import TopUp
from tests.festival.fest_helpers import client_for, make_account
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

EXPECTED_LIST_KEYS = {
    "ref",
    "participant",
    "state",
    "close_reason",
    "amount_paise",
    "coins",
    "created_at",
    "resolved_at",
    "exceptions",
    "reversal",
}
EXPECTED_DETAIL_KEYS = EXPECTED_LIST_KEYS | {"transaction_id", "payments"}
EXPECTED_PAYMENT_KEYS = {
    "ref",
    "state",
    "terminal_reason",
    "applied_outcome",
    "amount_paise",
    "receipt_outcomes",
}


def _plant_receipt(payment: Payment, outcome: str) -> None:
    raw = b"{}"
    WebhookReceipt.objects.create(
        provider="razorpay",
        event_key=f"ev_{uuid.uuid4().hex[:16]}",
        event_kind="CAPTURED",
        gateway_order_id=payment.gateway_order_id,
        gateway_payment_id=f"pay_{uuid.uuid4().hex[:12]}",
        payment_ref=payment.ref,
        amount_paise=payment.amount_paise,
        currency="INR",
        payment=payment,
        raw_body=raw,
        body_sha256="0" * 64,
        body_bytes=len(raw),
        signature="sig_test",
        signed_at=timezone.now(),
        source="WEBHOOK",
        outcome=outcome,
        processed_at=timezone.now(),
    )


def _new_topup(*, credit_pay: bool = False, mark_applied_not_applied: bool = False):
    tw.open_topups(10)
    p = tw.participant()
    type(p).objects.filter(pk=p.pk).update(full_name=f"Sensitive {uuid.uuid4().hex[:6]}")
    p.refresh_from_db()
    pc = tw.signed_in(p)
    shown = tw.started(pc, 10000)
    pay = tw.paying(pc, shown["id"])
    if credit_pay:
        assert deliver(pay).status_code == 200
    elif mark_applied_not_applied:
        # Close top-up expired first so payment delivery records SUCCESS + NOT_APPLIED
        now = timezone.now()
        TopUp.objects.filter(ref=shown["id"]).update(
            state="UNFULFILLED", close_reason="EXPIRED", resolved_at=now
        )
        assert deliver(pay).status_code == 200
    return p, TopUp.objects.get(ref=shown["id"]), Payment.objects.get(pk=pay.pk)


@pytest.mark.srs("FR-TOP-15", "FR-TOP-16", "FR-RBAC-4", "NFR-PRIV-1")
def test_exceptions_filters_shapes_privacy_and_validation():
    admin_acc = make_account(Role.ADMIN)
    cm_acc = make_account(Role.COIN_MANAGER)
    admin_c = client_for(admin_acc)
    cm_c = client_for(cm_acc)

    # Plant distinct top-ups for every exception filter
    _, tu_sna, _ = _new_topup(mark_applied_not_applied=True)

    receipt_outcomes = (
        "LATE_CAPTURE",
        "DUPLICATE_CAPTURE",
        "REFUNDED",
        "DISPUTED",
        "AMOUNT_MISMATCH",
        "ORDER_MISMATCH",
    )
    by_outcome: dict[str, TopUp] = {}
    for outcome in receipt_outcomes:
        _, tu_o, pay_o = _new_topup(credit_pay=True)
        _plant_receipt(pay_o, outcome)
        by_outcome[outcome] = tu_o

    p_rev, tu_rev, pay_rev = _new_topup(credit_pay=True)
    entry_rev = LedgerEntry.objects.get(pk=tu_rev.credit_entry_id)
    assert (
        tw.post(
            admin_c,
            "/api/admin/coins/reversals",
            {
                "transaction_id": entry_rev.ref,
                "reason": "Full reversal",
                "gateway_reason": "GATEWAY_REVERSAL",
                "evidence_payment": pay_rev.ref,
            },
            HTTP_IDEMPOTENCY_KEY=tw.new_key(),
        ).status_code
        == 201
    )

    p_short, tu_short, pay_short = _new_topup(credit_pay=True)
    vendor = make_vendor()
    item = make_item("PLATFORM", 0, price_coins=600, created_by=admin_acc, stock_total=0, stock_remaining=0)
    make_allocation(item, vendor, stock_total=0, stock_remaining=0)
    from apps.redemption.services import inventory

    inventory.adjust_stock(
        actor_id=admin_acc.pk,
        item_ref=item.ref,
        data={"kind": "RESTOCK", "quantity": 2, "reason": "Init"},
        request_key=red_key(),
        correlation_id=uuid.uuid4(),
    )
    rs = red_send(
        red_http(p_short),
        "POST",
        "/api/redemptions",
        {"token": tokens.sign(vendor.qr_token), "item": item.ref},
        key=red_key(),
    )
    assert rs.status_code == 201
    assert (
        red_send(
            red_http(vendor.account),
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": rs.json()["redemption"]["ref"]},
            key=red_key(),
        ).status_code
        == 200
    )
    entry_short = LedgerEntry.objects.get(pk=tu_short.credit_entry_id)
    assert (
        tw.post(
            admin_c,
            "/api/admin/coins/reversals",
            {
                "transaction_id": entry_short.ref,
                "reason": "Chargeback",
                "gateway_reason": "CHARGEBACK",
                "evidence_payment": pay_short.ref,
            },
            HTTP_IDEMPOTENCY_KEY=tw.new_key(),
        ).status_code
        == 201
    )

    # Check each exception filter isolates its exact top-up(s)
    r_sna = cm_c.get("/api/admin/topups?exception=SUCCESS_NOT_APPLIED")
    assert r_sna.status_code == 200 and [row["ref"] for row in r_sna.json()["results"]] == [tu_sna.ref]

    for outcome, expected_tu in by_outcome.items():
        resp = cm_c.get(f"/api/admin/topups?exception={outcome}")
        assert resp.status_code == 200, (outcome, resp.content)
        refs = [row["ref"] for row in resp.json()["results"]]
        assert refs == [expected_tu.ref], (outcome, refs)

    r_rev = cm_c.get("/api/admin/topups?exception=REVERSED")
    assert r_rev.status_code == 200
    assert {row["ref"] for row in r_rev.json()["results"]} == {tu_rev.ref, tu_short.ref}

    # A REJECTED reversal request keeps the reversal summary visible while NOT marking REVERSED (M-1 review fix)
    _p_rej, tu_rej, pay_rej = _new_topup(credit_pay=True)
    entry_rej = LedgerEntry.objects.get(pk=tu_rej.credit_entry_id)
    rev_rej_res = tw.post(
        cm_c,
        "/api/admin/coins/reversals",
        {
            "transaction_id": entry_rej.ref,
            "reason": "Will be rejected",
            "gateway_reason": "CHARGEBACK",
            "evidence_payment": pay_rej.ref,
        },
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    assert rev_rej_res.status_code == 202
    rev_rej_ref = rev_rej_res.json()["request"]["id"]
    assert (
        tw.post(
            admin_c, f"/api/admin/coins/reversals/{rev_rej_ref}/reject", {"reason": "Not valid"}
        ).status_code
        == 200
    )
    r_rev_after = cm_c.get("/api/admin/topups?exception=REVERSED")
    assert tu_rej.ref not in {row["ref"] for row in r_rev_after.json()["results"]}
    rej_detail = cm_c.get(f"/api/admin/topups/{tu_rej.ref}").json()["topup"]
    assert "REVERSED" not in rej_detail["exceptions"] and rej_detail["reversal"]["state"] == "REJECTED"

    r_short = cm_c.get("/api/admin/topups?exception=SHORTFALL")
    assert r_short.status_code == 200
    short_rows = r_short.json()["results"]
    assert [row["ref"] for row in short_rows] == [tu_short.ref]

    # Exact shapes and zero sensitive PII (X-9) across list and detail
    list_resp = cm_c.get(f"/api/admin/topups?participant={p_short.unique_user_id}&state=CREDITED")
    assert list_resp.status_code == 200 and len(list_resp.json()["results"]) == 1
    list_item = list_resp.json()["results"][0]
    assert set(list_item) == EXPECTED_LIST_KEYS
    assert set(list_item["participant"]) == {"unique_user_id"}
    assert p_short.full_name not in list_resp.content.decode()
    assert p_short.email not in list_resp.content.decode()
    assert pay_short.gateway_order_id not in list_resp.content.decode()

    det_resp = cm_c.get(f"/api/admin/topups/{tu_short.ref}")
    assert det_resp.status_code == 200
    det = det_resp.json()["topup"]
    assert set(det) == EXPECTED_DETAIL_KEYS
    assert det["transaction_id"] == entry_short.ref
    assert len(det["payments"]) == 1 and set(det["payments"][0]) == EXPECTED_PAYMENT_KEYS
    assert p_short.full_name not in det_resp.content.decode()
    assert pay_short.gateway_order_id not in det_resp.content.decode()

    # Paging and invalid inputs -> 400; malformed or missing ref -> 404
    paged = admin_c.get("/api/admin/topups?page=1&page_size=2")
    assert paged.status_code == 200 and len(paged.json()["results"]) == 2
    assert cm_c.get("/api/admin/topups?exception=BOGUS").status_code == 400
    assert cm_c.get("/api/admin/topups?state=BOGUS").status_code == 400
    assert cm_c.get("/api/admin/topups?extra=1").status_code == 400
    assert cm_c.get("/api/admin/topups?participant=bad\x00uid").status_code == 400
    assert cm_c.get("/api/admin/topups/NOT-A-REF").status_code == 404
    assert cm_c.get("/api/admin/topups/TU-23456789").status_code == 404
    assert p_rev is not None
