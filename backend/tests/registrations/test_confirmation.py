# ruff: noqa: E501
"""Slice 4.6b1a: payment confirmation through the REAL webhook, the payments core and the fake gateway
(plan 4.6b section 13; AT-REG-03b, 03j, 07, 08, 21; AT-CFG-05; AT-PAY-04, 05, 09; FR-PAY-3f; CF-2 to CF-13).

Webhooks are real signed fake-adapter deliveries, never direct callback calls. Every writing test ends with its
deferred triggers fired (`settled`)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Account, AccountState
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.events.models import RegisterableEvent
from apps.ledger import engine
from apps.ledger.models import LedgerEntry
from apps.notifications.models import EmailLog
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from apps.registrations import qr
from apps.registrations.models import CapacityReservation, OrderStateChange, Registration, RegistrationOrder
from tests.payments.helpers import capture_event, deliver, new_key, post, refresh, webhook
from tests.payments.helpers import receipts as payment_receipts
from tests.registrations.helpers import (
    all_immediate,
    checkout,
    client_for,
    lapse,
    make_event,
    make_participant,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


def start(client, events, total, **kwargs):
    """Checkout then initiate: the PENDING payment and the order's `OR-` ref."""
    created = checkout(client, events, total, **kwargs)
    assert created.status_code == 201, created.content
    ref = created.json()["order"]["order_id"]
    started = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert started.status_code == 201, started.content
    return Payment.objects.get(ref=started.json()["payment"]["id"]), ref


def order_of(ref):
    return RegistrationOrder.objects.get(ref=ref)


def rewards(participant):
    return list(
        LedgerEntry.objects.filter(participant_id=participant.pk, type="REGISTRATION_REWARD").order_by("id")
    )


@pytest.mark.srs(
    "AT-REG-03b",
    "AT-REG-21",
    "AT-REG-07",
    "FR-REG-6b",
    "FR-REG-10a",
    "FR-REG-14",
    "FR-REG-15",
    "FR-REG-19",
    "FR-REG-21",
)
def test_one_capture_pays_the_order_confirms_each_child_posts_the_reward_and_mints_the_qr(shopper):
    account, client = shopper
    events = [
        make_event(fee=10000, capacity=5, base_coin_reward=50),
        make_event(fee=20000, base_coin_reward=0),
        make_event(fee=5000, base_coin_reward=25),
    ]
    payment, ref = start(client, events, 35000)
    before = {
        e.pk: (e.places_taken, e.places_reserved, e.version)
        for e in RegisterableEvent.objects.filter(pk__in=[e.pk for e in events])
    }
    assert [b[1] for b in before.values()] == [1, 1, 1]
    response = deliver(payment)
    assert response.status_code == 200, response.content
    order = order_of(ref)
    assert order.state == "PAID" and order.paid_at is not None
    children = list(Registration.objects.filter(order=order).order_by("id"))
    assert len(children) == 3
    assert {c.state for c in children} == {"CONFIRMED"} and {c.paid_at for c in children} == {order.paid_at}
    assert all(c.is_paid and c.confirmed_at and len(c.qr_token) == 26 for c in children)
    assert len({c.qr_token for c in children}) == 3
    assert sorted(c.base_coins_awarded for c in children) == [0, 25, 50]
    assert set(CapacityReservation.objects.filter(order=order).values_list("state", flat=True)) == {
        "CONVERTED"
    }
    for event in RegisterableEvent.objects.filter(pk__in=[e.pk for e in events]):
        taken, reserved, version = before[event.pk]
        assert (event.places_taken, event.places_reserved, event.version) == (taken + 1, 0, version)  # R-d
    entries = rewards(account)
    assert sorted(e.amount for e in entries) == [25, 50]  # a reward of 0 posts nothing (CF-8)
    assert all(
        e.idempotency_key == f"REGISTRATION_REWARD:registration:{c.ref}:{account.pk}"
        for e, c in zip(
            sorted(entries, key=lambda e: e.amount),
            sorted([c for c in children if c.base_coins_awarded], key=lambda c: c.base_coins_awarded),
            strict=True,
        )
    )
    assert len({e.source_id for e in entries}) == 2
    history = list(
        OrderStateChange.objects.filter(order=order)
        .order_by("id")
        .values_list("to_state", "cause", "actor_type")
    )
    assert history == [
        ("AWAITING_PAYMENT", "SUBMITTED", "PARTICIPANT"),
        ("PAID", "PAYMENT_SUCCEEDED", "SYSTEM"),
    ]
    # the emails (outbox rows in the same transaction): one per confirmed child and one for the payment
    confirmed_rows = EmailLog.objects.filter(template="registration_confirmed")
    assert sorted(confirmed_rows.values_list("purpose", flat=True)) == sorted(c.ref for c in children)
    payment_rows = EmailLog.objects.filter(template="registration_payment_confirmed")
    assert list(payment_rows.values_list("purpose", flat=True)) == [ref]
    # reads (CF-17): the registration shows its QR payload, the order its paid_at
    body = client.get(f"/api/registrations/{children[0].ref}").json()["registration"]
    assert body["state"] == "CONFIRMED" and body["is_paid"] and body["paid_at"] and body["confirmed_at"]
    event_ref = RegisterableEvent.objects.get(pk=children[0].event_id).ref
    assert qr.verify(body["qr"]["payload"], event_ref=event_ref) == children[0].qr_token
    assert client.get(f"/api/orders/{ref}").json()["order"]["paid_at"] == body["paid_at"]


@pytest.mark.srs("AT-PAY-04", "FR-PAY-7")
@pytest.mark.srs("AT-PAY-04", "FR-PAY-7", scope="infrastructure")
def test_the_same_capture_three_times_confirms_once(shopper):
    account, client = shopper
    event = make_event(fee=10000, base_coin_reward=40)
    payment, ref = start(client, [event], 10000)
    body = capture_event(payment, event_id="evt_regthree")
    assert [webhook(body).status_code for _ in range(3)] == [200, 200, 200]
    assert order_of(ref).state == "PAID"
    assert (
        len(rewards(account)) == 1
        and OrderStateChange.objects.filter(order__ref=ref, to_state="PAID").count() == 1
    )
    assert AuditLog.objects.filter(action="registration.confirmed").count() == 1
    assert Registration.objects.filter(participant=account).count() == 1  # no duplicate registration
    assert EmailLog.objects.filter(template="registration_confirmed").count() == 1
    assert refresh(payment).applied_outcome == "APPLIED"


@pytest.mark.srs("AT-REG-08", "FR-REG-7", "FR-REG-10a")
def test_the_confirmation_does_not_retest_capacity_window_or_eligibility(shopper):
    account, client = shopper
    event = make_event(fee=10000, capacity=2, base_coin_reward=10)
    payment, ref = start(client, [event], 10000)
    other = make_participant()
    assert checkout(client_for(other), [event], 10000).status_code == 201  # the event is now full
    RegisterableEvent.objects.filter(pk=event.pk).update(
        registration_closes_at=timezone.now() - timedelta(minutes=1)
    )
    assert deliver(payment).status_code == 200
    child = Registration.objects.get(order__ref=ref)
    assert child.state == "CONFIRMED"
    event.refresh_from_db()
    assert (event.places_taken, event.places_reserved) == (
        1,
        1,
    )  # the other participant's place is still held


@pytest.mark.srs("AT-CFG-05", "FR-CFG-14", "FR-CFG-15")
def test_a_reward_changed_after_coins_were_issued_applies_only_to_later_confirmations(shopper):
    account, client = shopper
    event = make_event(fee=10000, base_coin_reward=50)
    p1, r1 = start(client, [event], 10000)
    assert deliver(p1).status_code == 200
    RegisterableEvent.objects.filter(pk=event.pk).update(base_coin_reward=80)
    second = make_participant()
    p2, r2 = start(client_for(second), [event], 10000)
    assert deliver(p2).status_code == 200
    first = Registration.objects.get(order__ref=r1)
    later = Registration.objects.get(order__ref=r2)
    assert (first.base_coins_awarded, later.base_coins_awarded) == (50, 80)
    assert [e.amount for e in rewards(account)] == [50] and [e.amount for e in rewards(second)] == [80]


@pytest.mark.srs("AT-REG-03j", "FR-PAY-3f", "FR-REG-6e")
def test_an_all_free_selection_is_paid_in_the_checkout_itself(shopper):
    account, client = shopper
    free = [make_event(fee=0, base_coin_reward=15), make_event(fee=0, base_coin_reward=0)]
    first = checkout(client, free, 0, key="zero-total-key-1")
    assert first.status_code == 201, first.content
    order = first.json()["order"]
    assert order["state"] == "PAID" and order["payment"] is None
    assert [i["registration_state"] for i in order["line_items"]] == ["CONFIRMED", "CONFIRMED"]
    assert Payment.objects.count() == 0
    children = list(Registration.objects.filter(order__ref=order["order_id"]))
    assert all(c.qr_token and c.confirmed_at and c.is_paid for c in children)
    assert [e.amount for e in rewards(account)] == [15]
    assert EmailLog.objects.filter(template="registration_confirmed").count() == 2  # one per child
    assert not EmailLog.objects.filter(template="registration_payment_confirmed").exists()  # nothing was paid
    history = list(
        OrderStateChange.objects.filter(order__ref=order["order_id"])
        .order_by("id")
        .values_list("to_state", "cause", "actor_type")
    )
    assert history[-1] == ("PAID", "ZERO_TOTAL", "PARTICIPANT")
    replay = checkout(client, free, 0, key="zero-total-key-1")
    assert (
        replay.status_code in (200, 201)
        and replay.json()["replayed"] is True
        and replay.json()["order"]["state"] == "PAID"
    )
    assert len(rewards(account)) == 1
    refused = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order["order_id"]},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert refused.status_code == 409 and refused.json()["code"] == "ORDER_ALREADY_PAID"
    mixed = checkout(client, [make_event(fee=0), make_event(fee=2000)], 2000)
    assert mixed.json()["order"]["state"] == "AWAITING_PAYMENT"


@pytest.mark.srs("AT-REG-03c", "AT-REG-03d", "FR-REG-6c", "FR-REG-6d", "FR-REG-18", scope="infrastructure")
def test_a_payer_suspended_before_the_capture_is_paid_but_not_confirmed_and_earns_nothing(shopper):
    account, client = shopper
    event = make_event(fee=10000, base_coin_reward=50)
    payment, ref = start(client, [event], 10000)
    other = make_participant()
    p2, r2 = start(client_for(other), [event], 10000)
    type(account).objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)
    assert deliver(payment).status_code == 200
    assert deliver(p2).status_code == 200  # independence per payer
    child = Registration.objects.get(order__ref=ref)
    assert order_of(ref).state == "PAID" and (child.state, child.is_paid) == (
        "PENDING_TEAM_CONFIRMATION",
        True,
    )
    assert child.qr_token is None and child.confirmed_at is None and child.base_coins_awarded is None
    assert rewards(account) == [] and Registration.objects.get(order__ref=r2).state == "CONFIRMED"
    assert AuditLog.objects.filter(action="registration.confirmation_held").count() == 1
    assert not EmailLog.objects.filter(
        template="registration_confirmed", account=account
    ).exists()  # held: none
    event.refresh_from_db()
    assert (event.places_taken, event.places_reserved) == (2, 0)


@pytest.mark.srs("FR-REG-10a", "OD-18")
@pytest.mark.parametrize("kind", ["order.failed", "payment.cancelled"])
def test_a_failed_or_cancelled_payment_fails_the_order_releases_the_places_and_allows_no_retry(shopper, kind):
    account, client = shopper
    event = make_event(fee=10000, capacity=1, base_coin_reward=50)
    payment, ref = start(client, [event], 10000)
    assert webhook(capture_event(payment, event=kind)).status_code == 200
    order = order_of(ref)
    assert order.state == "FAILED" and order.failed_at is not None
    assert set(CapacityReservation.objects.filter(order=order).values_list("state", "release_reason")) == {
        ("RELEASED", "ORDER_FAILED")
    }
    assert (
        Registration.objects.get(order=order).state == "VOID"
        and Registration.objects.get(order=order).void_reason == "ORDER_FAILED"
    )
    assert rewards(account) == []
    again = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert again.status_code == 409 and again.json()["code"] == "RESERVATION_EXPIRED"
    assert checkout(client, [event], 10000).status_code == 201  # a new registration; the place is free again
    assert AuditLog.objects.filter(action="registration.order_failed").count() == 1


@pytest.mark.srs("AT-PAY-05", "FR-PAY-11", scope="infrastructure")
def test_a_payment_timeout_shorter_than_the_hold_fails_the_order_and_a_later_capture_is_late(
    shopper, advance
):
    """B-2 (ED-22): SETTING-branch expiry. Hold 60 minutes, payment timeout 5: the payments job expires the
    payment (TIMEOUT) and the order is FAILED `PAYMENT_EXPIRED` with its place released."""
    from apps.payments import jobs
    from tests.festival.fest_helpers import admin_client, configured

    admin = admin_client()
    configured(
        admin, {"registration_hold_minutes": 60, "payment_pending_timeout_minutes": 5}, reason="B-2 test"
    )
    account, client = shopper
    event = make_event(fee=10000, base_coin_reward=50)
    payment, ref = start(client, [event], 10000)
    assert payment.deadline_source == "SETTING"
    advance(6 * 60)
    assert jobs.expire_due().done == 1
    assert refresh(payment).state == "EXPIRED" and refresh(payment).terminal_reason == "TIMEOUT"
    order = order_of(ref)
    assert order.state == "FAILED" and order.failed_at is not None
    history = list(
        OrderStateChange.objects.filter(order=order).order_by("id").values_list("to_state", "cause")
    )
    assert history[-1] == ("FAILED", "PAYMENT_EXPIRED")
    assert Registration.objects.get(order=order).void_reason == "ORDER_FAILED"
    assert webhook(capture_event(payment)).status_code == 200  # a late capture is recorded, never applied
    assert order_of(ref).state == "FAILED" and rewards(account) == []
    assert [r.outcome for r in payment.receipts.all()] == ["LATE_CAPTURE"]


@pytest.mark.srs("AT-PAY-05", "FR-PAY-11", scope="infrastructure")
def test_a_late_capture_with_the_payment_timeout_below_the_hold_expires_first_then_records_late(
    shopper, advance
):
    from tests.festival.fest_helpers import admin_client, configured

    configured(
        admin_client(), {"registration_hold_minutes": 60, "payment_pending_timeout_minutes": 5}, reason="B-2"
    )
    account, client = shopper
    payment, ref = start(client, [make_event(fee=10000, base_coin_reward=50)], 10000)
    advance(6 * 60)
    assert webhook(capture_event(payment)).status_code == 200  # Tx-P's expire-first (a CONFIRM lock, M-1)
    assert refresh(payment).state == "EXPIRED" and order_of(ref).state == "FAILED" and rewards(account) == []


@pytest.mark.srs("FR-REG-14", "AT-PAY-09", "FR-LDG-8")
def test_a_fault_while_posting_rolls_the_whole_confirmation_back_and_the_next_delivery_confirms(
    shopper, monkeypatch
):
    account, client = shopper
    events = [make_event(fee=10000, base_coin_reward=5), make_event(fee=10000, base_coin_reward=7)]
    payment, ref = start(client, events, 20000)
    calls = {"n": 0}

    def boom(name):
        if name == "balance_updated":
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("planted fault")

    monkeypatch.setattr(engine, "fault_point", boom)
    body = capture_event(payment, event_id="evt_fault")
    try:
        response = webhook(body)
    except RuntimeError:
        response = None
    assert response is None or response.status_code >= 500
    all_immediate()
    assert refresh(payment).state == "PENDING" and order_of(ref).state == "AWAITING_PAYMENT"
    assert (
        rewards(account) == []
        and Registration.objects.filter(order__ref=ref, state="PENDING_PAYMENT").count() == 2
    )
    assert not EmailLog.objects.filter(
        template__startswith="registration_"
    ).exists()  # a rollback queues nothing
    monkeypatch.undo()
    assert webhook(body).status_code == 200
    assert order_of(ref).state == "PAID" and len(rewards(account)) == 2


@pytest.mark.srs("FR-REG-5c", "FR-PAY-7", scope="infrastructure")
def test_a_capture_recorded_after_the_hold_expires_the_order_in_the_same_transaction(shopper, monkeypatch):
    """4.6b review H-1 / N-8: the callback's own instant check; the order expires, the money is NOT_APPLIED.
    Deliberate change (owner decision 16): a webhook notice received before the hold now confirms the order, so
    this is an Admin-applied missed capture, which has no notice."""
    from apps.accounts.models import Role
    from apps.payments import reconcile
    from apps.registrations import transitions
    from tests.festival.fest_helpers import make_account

    account, client = shopper
    event = make_event(fee=10000, base_coin_reward=50)
    payment, ref = start(client, [event], 10000)
    expires = order_of(ref).reservation_expires_at
    real = transitions.clock.checkout_instant
    monkeypatch.setattr(
        transitions.clock, "checkout_instant", lambda: max(real(), expires + timedelta(seconds=1))
    )
    sim.capture(gateway_order_id=payment.gateway_order_id)
    admin = make_account(Role.ADMIN)
    reconcile.apply_missed(
        payment_ref=payment.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="missed"
    )
    payment = refresh(payment)
    assert (payment.state, payment.applied_outcome, payment.applied_reason) == (
        "SUCCESS",
        "NOT_APPLIED",
        "RESERVATION_LAPSED",
    )
    order = order_of(ref)
    assert order.state == "EXPIRED" and rewards(account) == []
    assert Registration.objects.get(order=order).state == "VOID"


@pytest.mark.srs("FR-REG-19", "FR-REG-21", "FR-REG-22", scope="infrastructure")
def test_the_qr_payload_verifies_only_for_its_event_and_signature():
    ref, other = "EV-7K2M9QXA", "EV-7K2M9QXB"
    token = qr.new_token()
    assert len(token) == 26
    value = qr.payload(event_ref=ref, token=token)
    assert len(value) <= 128 and qr.verify(value, event_ref=ref) == token
    assert qr.verify(value, event_ref=other) == qr.QrInvalid(qr.QrReason.WRONG_EVENT)
    flipped = value[:-1] + ("A" if value[-1] != "A" else "B")
    assert qr.verify(flipped, event_ref=ref) == qr.QrInvalid(qr.QrReason.BAD_SIGNATURE)
    for bad in (
        "",
        "x",
        value[:-5],
        value + "x" * 40,
        "R1.EV-7K2M9QXA.\x00:" + "A" * 43,
        "R1.É:" + "A" * 43,
        None,
        5,
    ):
        assert isinstance(qr.verify(bad, event_ref=ref), qr.QrInvalid)
    other_salt = qr.Signer(salt="another", algorithm="sha256").sign(f"R1.{ref}.{token}")
    assert qr.verify(other_salt, event_ref=ref) == qr.QrInvalid(qr.QrReason.BAD_SIGNATURE)


@pytest.mark.srs("FR-REG-19", scope="infrastructure")
def test_the_schema_refuses_a_malformed_or_repeated_qr_token_and_a_double_confirmation(shopper):
    from tests.ledger.helpers import sqlstate

    account, client = shopper
    event = make_event(fee=10000)
    payment, ref = start(client, [event], 10000)
    assert deliver(payment).status_code == 200
    child = Registration.objects.get(order__ref=ref)
    assert (
        sqlstate("UPDATE registrations_registration SET qr_token = 'lowercase' WHERE id = %s", [child.pk])
        is not None
    )
    assert (
        sqlstate(
            "UPDATE registrations_registration SET qr_token = %s WHERE id = %s", [qr.new_token(), child.pk]
        )
        == "23001"
    )  # set once
    assert (
        sqlstate("UPDATE registrations_registration SET state = 'PENDING_PAYMENT' WHERE id = %s", [child.pk])
        == "23001"
    )  # no edge back
    assert (
        sqlstate(
            "UPDATE registrations_registrationorder SET state = 'AWAITING_PAYMENT', paid_at = NULL WHERE id = %s",
            [child.order_id],
        )
        is not None
    )


@pytest.mark.srs("AT-PAY-26")
@pytest.mark.srs("AT-PAY-26", "FR-ANL-17", scope="infrastructure")
def test_apply_missed_confirms_through_the_same_callback_with_the_admin_as_the_actor(shopper):
    """SD-120 B2: a missed capture applied by an Admin reaches `on_success` through the normal Tx-P; the reward's
    ledger actor, the order history and the audit rows name the Admin (never SYSTEM)."""
    from apps.accounts.models import Role
    from apps.payments import reconcile
    from tests.festival.fest_helpers import make_account

    account, client = shopper
    admin = make_account(Role.ADMIN)
    event = make_event(fee=10000, base_coin_reward=30)
    payment, ref = start(client, [event], 10000)
    sim.capture(
        gateway_order_id=payment.gateway_order_id, gateway_payment_id="pay_missed_reg"
    )  # no webhook came
    result = reconcile.apply_missed(
        payment_ref=payment.ref,
        actor_id=admin.pk,
        correlation_id=uuid.uuid4(),
        reason="The webhook was missed",
    )
    assert result.outcome == "APPLIED"
    order = order_of(ref)
    assert order.state == "PAID" and Registration.objects.get(order=order).state == "CONFIRMED"
    [entry] = rewards(account)
    assert entry.amount == 30
    history = list(
        OrderStateChange.objects.filter(order=order).order_by("id").values_list("to_state", "actor_type")
    )
    assert history[-1] == ("PAID", "STAFF")
    confirmed = AuditLog.objects.get(action="registration.confirmed")
    assert confirmed.actor_id == admin.pk
    # a suspended Admin is refused before any write
    other_payment, other_ref = start(make_participant_client(), [make_event(fee=5000)], 5000)
    sim.capture(gateway_order_id=other_payment.gateway_order_id)
    Account.objects.filter(pk=admin.pk).update(state=AccountState.SUSPENDED)
    with pytest.raises(ApiError):
        reconcile.apply_missed(
            payment_ref=other_payment.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="x"
        )
    assert order_of(other_ref).state == "AWAITING_PAYMENT"


def make_participant_client():
    return client_for(make_participant())


@pytest.mark.srs("FR-PAY-7", scope="infrastructure")
def test_confirm_with_skip_locked_returns_none_when_an_event_is_busy_and_the_amount_has_two_decimals(shopper):
    """Review L-1 (a busy event row is a skip) and L-2 (49,950 paise reads Rs 499.50)."""
    from django.db import transaction

    from apps.payments.payables import Purpose
    from apps.registrations import emails, locks

    assert emails._rupees(49950) == "Rs 499.50" and emails._rupees(100) == "Rs 1.00"
    account, client = shopper
    event = make_event(fee=10000)
    payment, ref = start(client, [event], 10000)
    order = order_of(ref)
    from apps.registrations import locks as registration_locks

    real = registration_locks._lock_one
    registration_locks._lock_one = lambda table, pk, mode, *, skip_locked: (
        False if table == "events_registerableevent" else real(table, pk, mode, skip_locked=skip_locked)
    )
    try:
        with transaction.atomic():
            assert locks.acquire_confirm(order.pk, actor_id=None, skip_locked=True) is None
            transaction.set_rollback(True)
    finally:
        registration_locks._lock_one = real
    assert Purpose.CONFIRM and order_of(ref).state == "AWAITING_PAYMENT"


@pytest.mark.srs("FR-REG-19", scope="infrastructure")
def test_only_a_qr_key_collision_is_retried(monkeypatch):
    from django.db import IntegrityError

    from apps.registrations import confirmation

    class Other(IntegrityError):
        pass

    calls = {"n": 0}

    def boom(*args, **kwargs):
        calls["n"] += 1
        raise Other("not the token key")

    monkeypatch.setattr(confirmation, "constraint_name", lambda exc: "some_other_constraint")
    monkeypatch.setattr(
        confirmation.Registration.objects, "filter", lambda **kw: type("Q", (), {"update": boom})()
    )
    with pytest.raises(IntegrityError):
        confirmation._confirm_with_token(1, instant=timezone.now(), reward=0)
    assert calls["n"] == 1  # re-raised at once, never retried


# --- Owner decision 16: a notice received before the deadline, processed after it --------------------------


def _notice_stored_then_the_hold_lapses(payment, ref, monkeypatch):
    """Store the signed notice while the order's callback cannot run, then back-date the hold so that it ended
    just after the notice was received and before now."""
    from apps.payments.models import WebhookReceipt
    from apps.registrations import payable

    with monkeypatch.context() as patch:
        patch.delitem(payable.TRANSITIONS, "success")
        assert deliver(payment).status_code == 503
    received = WebhookReceipt.objects.get(payment=payment).received_at
    order = order_of(ref)
    back = order.reservation_expires_at - received - timedelta(microseconds=500)
    lapse(order, by=f"{back.total_seconds():.6f} seconds")


@pytest.mark.srs("FR-REG-5c", "FR-PAY-11", scope="infrastructure")
def test_a_notice_received_in_time_confirms_the_order_after_the_hold_lapsed(shopper, monkeypatch):
    from apps.payments import jobs, processing
    from apps.registrations import expiry, verify

    account, client = shopper
    event = make_event(fee=10000, capacity=1, base_coin_reward=30)
    payment, ref = start(client, [event], 10000)
    _notice_stored_then_the_hold_lapses(payment, ref, monkeypatch)
    order = order_of(ref)
    assert expiry.expire_order(order_id=order.pk, correlation_id=uuid.uuid4()) is False
    assert refresh(payment).state == "PENDING"
    [receipt] = payment_receipts(payment)
    assert processing.process(receipt_id=receipt.pk, source="WEBHOOK").outcome == "APPLIED"
    order = order_of(ref)
    assert order.state == "PAID" and order.paid_at == receipt.received_at
    assert Registration.objects.get(order=order).state == "CONFIRMED"
    assert refresh(payment).applied_outcome == "APPLIED" and jobs.expire_due().done == 0
    event.refresh_from_db()
    assert (event.places_taken, event.places_reserved, len(rewards(account))) == (1, 0, 1)
    assert verify.problems() == []


@pytest.mark.srs("FR-REG-5c", "FR-REG-10", scope="infrastructure")
def test_a_notice_received_in_time_never_oversells_a_place_taken_after_the_hold_lapsed(shopper, monkeypatch):
    from apps.payments import processing

    account, client = shopper
    event = make_event(fee=10000, capacity=1, base_coin_reward=30)
    payment, ref = start(client, [event], 10000)
    _notice_stored_then_the_hold_lapses(payment, ref, monkeypatch)
    # another participant takes the only place while the first notice waits (the lapsed hold is not counted)
    other = checkout(make_participant_client(), [event], 10000)
    assert other.status_code == 201, other.content
    [receipt] = payment_receipts(payment)
    assert processing.process(receipt_id=receipt.pk, source="WEBHOOK").outcome == "APPLIED"
    payment = refresh(payment)
    assert (payment.state, payment.applied_outcome, payment.applied_reason) == (
        "SUCCESS",
        "NOT_APPLIED",
        "RESERVATION_LAPSED_EVENT_FULL",
    )
    assert order_of(ref).state == "EXPIRED" and rewards(account) == []
    event.refresh_from_db()
    assert (event.places_taken, event.places_reserved) == (0, 1)
