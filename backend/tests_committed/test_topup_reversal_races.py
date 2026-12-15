# ruff: noqa: S101, S608, E501
"""Committed concurrency races for top-up reversals (slice 4.11a2 §C.6 R1-R3).

Run as its own session: `pytest tests_committed`.
"""

from __future__ import annotations

import uuid

import pytest
from django.db import connections
from django.db.backends.signals import connection_created

from apps.accounts.models import Account, Role, SecurityState
from apps.festival.models import PlatformSettings
from apps.ledger import corrections, locks
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.payments import clock, webhook
from apps.payments import initiation as payment_initiation
from apps.payments.adapters import fake_simulator as sim
from apps.redemption import tokens
from apps.redemption.services import flow, inventory
from apps.topups import initiation
from apps.topups import verify as topups_verify
from apps.topups.models import TopUp
from tests.ledger.helpers import make_participant, state_of
from tests.redemption.world import make_allocation, make_item, make_vendor
from tests.redemption.world import new_key as red_key
from tests_committed.race import active_admin, committed, new_staff, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-TOP-15", "FR-TOP-16", "FR-LDG-17", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _world():
    sim.reset()
    committed(
        lambda: PlatformSettings.objects.filter(pk=1).update(
            topup_coins_per_rupee=10,
            topup_min_amount_paise=None,
            topup_max_total_paise=None,
            coin_expiry_at=None,
            topup_initiations_per_participant=1000,
        )
    )
    yield
    sim.reset()


@pytest.fixture(autouse=True)
def _lock_timeout():
    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


def _new_credited_topup(amount_paise: int = 10000) -> tuple[int, str, str]:
    """Commit a fresh participant + CREDITED top-up via real payment webhook; return (payer_id, credit_ref, payment_ref)."""

    def setup():
        sim.reset()
        account = make_participant()
        req = initiation.parse_request(
            {
                "amount_paise": amount_paise,
                "expected_coins": amount_paise // 100 * 10,
                "terms_version": 1,
                "terms_accepted": True,
                "coin_expiry_at": None,
            }
        )
        out = initiation.initiate(
            payer_id=account.pk,
            request=req,
            idempotency_key=f"race-tu-{uuid.uuid4().hex[:12]}",
            correlation_id=uuid.uuid4(),
        )
        tu_ref = out.body["topup"]["id"]
        pay_res = payment_initiation.initiate(
            payer=account,
            target_type="TOPUP",
            target_ref=tu_ref,
            key=f"race-pay-{uuid.uuid4().hex[:12]}",
            correlation_id=uuid.uuid4(),
        )
        pay = pay_res.payment
        body = sim.event_body(
            event="payment.captured",
            order_id=pay.gateway_order_id,
            payment_id=f"pay_{uuid.uuid4().hex[:14]}",
            receipt=pay.ref,
            amount=pay.amount_paise,
            event_id=f"evt_{uuid.uuid4().hex[:12]}",
        )
        webhook.receive(
            body=body,
            headers=sim.signed_headers(body, timestamp=int(clock.now().timestamp())),
            address="203.0.113.7",
        )
        tu = TopUp.objects.get(ref=tu_ref)
        entry_ref = LedgerEntry.objects.values_list("ref", flat=True).get(pk=tu.credit_entry_id)
        return account.pk, entry_ref, pay.ref

    return committed(setup)


def _reverse(actor_id: int, entry_ref: str, payment_ref: str, reason: str = "Race reversal"):
    return lambda: (
        corrections.request_reversal(
            actor_id=actor_id,
            transaction_id=entry_ref,
            reason=reason,
            request_key=f"rev-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
            gateway_reason="CHARGEBACK",
            evidence_payment=payment_ref,
        ).status
    )


def _assert_clean(participant_id: int, credit_ref: str = ""):
    def check():
        assert ledger_verify.problems([participant_id]) == []
        problems = topups_verify.problems()
        # Other committed races seed bare TOPUP_CREDIT entries without TopUp rows (cf. test_topup_races.py).
        filtered = [
            line
            for line in problems
            if "top-up credit entry with no CREDITED top-up" not in line
            or (credit_ref and credit_ref in line)
        ]
        assert filtered == []
        connections.close_all()

    committed(check)


def test_r1_two_topup_reversal_requests_for_one_credit_serialize_one_wins(monkeypatch, observer):
    """R1: Two concurrent reversal requests for one TOPUP_CREDIT serialize cleanly: one 201/202, one 409."""
    payer_id, credit_ref, pay_ref = _new_credited_topup()
    admin1 = active_admin()
    cm = new_staff(Role.COIN_MANAGER, security_state=SecurityState.NONE)

    results = pause_race(
        monkeypatch,
        observer,
        _reverse(admin1, credit_ref, pay_ref, "First"),
        _reverse(cm, credit_ref, pay_ref, "Second"),
        owner=locks,
        name="after_balances_locked",
    )

    assert results["first"] == ("ok", 201)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert "transaction_id" in results.get("second_errors", {})
    assert committed(lambda: ReversalRequest.objects.filter(participant_id=payer_id).count()) == 1
    _assert_clean(payer_id, credit_ref)


@pytest.mark.parametrize("first_op", ["hold", "reversal"])
def test_r2_admin_reversal_vs_redemption_start_both_orders_preserve_invariants(
    monkeypatch, observer, first_op
):
    """R2: Admin top-up reversal against redemption start for 800 of 1000 coins; balance never negative and recovered+shortfall=1000."""
    payer_id, credit_ref, pay_ref = _new_credited_topup(amount_paise=10000)  # 1000 coins
    admin_id = active_admin()

    def setup_stall():
        admin_acc = Account.objects.get(pk=admin_id)
        vendor = make_vendor()
        item = make_item(
            "PLATFORM", 0, price_coins=800, created_by=admin_acc, stock_total=0, stock_remaining=0
        )
        make_allocation(item, vendor, stock_total=0, stock_remaining=0)
        inventory.adjust_stock(
            actor_id=admin_acc.pk,
            item_ref=item.ref,
            data={"kind": "RESTOCK", "quantity": 5, "reason": "Race stock"},
            request_key=red_key(),
            correlation_id=uuid.uuid4(),
        )
        return tokens.sign(vendor.qr_token), item.ref

    payload, item_ref = committed(setup_stall)

    def start_hold():
        return flow.start(
            participant=Account.objects.get(pk=payer_id),
            token=payload,
            item_ref=item_ref,
            request_key=f"rdm-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        ).status

    rev_fn = _reverse(admin_id, credit_ref, pay_ref, "Race shortfall reversal")
    if first_op == "hold":
        first, second = start_hold, rev_fn
    else:
        first, second = rev_fn, start_hold

    results = pause_race(
        monkeypatch,
        observer,
        first,
        second,
        owner=locks,
        name="after_balances_locked",
    )

    if first_op == "hold":
        assert results["first"] == ("ok", 201)
        assert results["second"] == ("ok", 201)
    else:
        assert results["first"] == ("ok", 201)
        assert results["second"] == ("refused", 409, "INSUFFICIENT_COINS")

    def verify_balances():
        payer = Account.objects.get(pk=payer_id)
        confirmed, held, _ = state_of(payer)
        assert confirmed >= 0 and confirmed - held >= 0
        credit_entry = LedgerEntry.objects.get(ref=credit_ref)
        rev_entry = LedgerEntry.objects.get(linked_entry=credit_entry, type="TOPUP_REVERSAL")
        recovered = abs(rev_entry.balance_effect)
        assert recovered + rev_entry.shortfall == credit_entry.amount
        if first_op == "hold":
            assert (recovered, rev_entry.shortfall, confirmed, held) == (200, 800, 800, 800)
        else:
            assert (recovered, rev_entry.shortfall, confirmed, held) == (1000, 0, 0, 0)

    committed(verify_balances)
    _assert_clean(payer_id, credit_ref)


def test_r3_two_admins_approve_waiting_topup_reversal_one_wins(monkeypatch, observer):
    """R3: Two Admins approve one waiting Coin Manager top-up reversal request; one applies (200), one gets 409 errors.state."""
    payer_id, credit_ref, pay_ref = _new_credited_topup()
    cm = new_staff(Role.COIN_MANAGER, security_state=SecurityState.NONE)
    admin1 = active_admin()
    admin2 = active_admin()
    req_ref = committed(
        lambda: (
            corrections.request_reversal(
                actor_id=cm,
                transaction_id=credit_ref,
                reason="Waiting top-up reversal",
                request_key=f"req-{uuid.uuid4().hex[:16]}",
                correlation_id=uuid.uuid4(),
                gateway_reason="GATEWAY_REVERSAL",
                evidence_payment=pay_ref,
            ).request.ref
        )
    )

    def approve_as(admin_pk: int):
        return lambda: (
            corrections.approve(
                actor_id=admin_pk,
                table=corrections.Kind.REVERSAL,
                ref=req_ref,
                note="Concurrent approve",
                correlation_id=uuid.uuid4(),
            ).status
        )

    results = pause_race(
        monkeypatch,
        observer,
        approve_as(admin1),
        approve_as(admin2),
        owner=corrections,
        name="after_request_locked",
    )

    assert results["first"] == ("ok", 200)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert "state" in results.get("second_errors", {})
    assert committed(lambda: ReversalRequest.objects.get(ref=req_ref).state) == "APPLIED"
    assert (
        committed(lambda: LedgerEntry.objects.filter(participant_id=payer_id, type="TOPUP_REVERSAL").count())
        == 1
    )
    _assert_clean(payer_id, credit_ref)
