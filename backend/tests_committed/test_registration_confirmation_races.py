# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Payment confirmation under concurrency (plan 4.6b section 13.1, races R1, R2 (in
`test_registration_payable_races.py`), R4, R6 and R8; slice 4.6b1a), on real worker connections that commit.
Run as its own session: `pytest tests_committed`.

The handler and the `registration` ledger source come from `RegistrationsConfig.ready()`; builders come from
`tests/registrations/helpers.py`. Every race uses NEW participants and events (payment and registration rows can
never be deleted) and builds its own fixtures: this suite loads no app conftest.

MUTATIONS (expected, not yet run): R1 without the order's AWAITING re-check and the transition guard gives a
500 or a second entry; R4 conversion without the recount makes `events_event_capacity_respected` refuse and the
webhook not 200; R6 with `acquire(CONFIRM)` taking G8 before `ledger.lock()` gives 40P01; R8 with the state
branch removed gives a `LedgerRefusal`, Tx-P rolls back and the webhook answers 503."""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta

import pytest
from django.db import OperationalError, connections, transaction
from django.db.backends.signals import connection_created
from django.utils import timezone

from apps.accounts.models import Account, AccountState
from apps.ledger import locks as ledger_locks
from apps.payments import clock, initiation, webhook
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from apps.registrations import checkout, locks
from apps.registrations import selection as payload
from apps.registrations import verify as registration_verify
from tests.registrations.helpers import make_event, make_participant
from tests_committed.race import committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("AT-PAY-04", "AT-REG-08", "FR-REG-14", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _world():
    sim.reset()

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)
    sim.reset()


def make_world(*, fee: int = 10000, reward: int = 25, capacity: int | None = None, events: int = 1):
    """A committed payer and events; returns (payer pk, [event slugs])."""

    def make():
        with transaction.atomic():
            evs = [make_event(fee=fee, capacity=capacity, base_coin_reward=reward) for _ in range(events)]
            payer = make_participant()
        return payer.pk, [e.slug for e in evs]

    return committed(make)


def submit(payer_id: int, slugs: list[str], total: int):
    return lambda: (
        checkout.submit(
            payer_id=payer_id,
            entries=payload.Selection(tuple(payload.Entry(s, None) for s in slugs), total),
            request_key=f"race-{uuid.uuid4().hex[:20]}",
            correlation_id=uuid.uuid4(),
        ).order
    )


def start(payer_id: int, order_ref: str) -> Payment:
    def run():
        result = initiation.initiate(
            payer=Account.objects.get(pk=payer_id),
            target_type="REGISTRATION_ORDER",
            target_ref=order_ref,
            key=f"key-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        )
        return result.payment.pk

    return Payment.objects.get(pk=committed(run))


def capture(payment: Payment) -> bytes:
    return sim.event_body(
        event="payment.captured",
        order_id=payment.gateway_order_id,
        payment_id=f"pay_{uuid.uuid4().hex[:14]}",
        receipt=payment.ref,
        amount=payment.amount_paise,
        event_id=f"evt_{uuid.uuid4().hex[:12]}",
    )


def deliver(body: bytes):
    return lambda: (
        webhook.receive(
            body=body,
            headers=sim.signed_headers(body, timestamp=int(clock.now().timestamp())),
            address="203.0.113.7",
        ).status
    )


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def clean() -> None:
    assert committed(registration_verify.problems) == []


def entries_of(observer, payer_id: int) -> int:
    return scalar(
        observer,
        "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = 'REGISTRATION_REWARD'",
        [payer_id],
    )


def ordered(payer_id: int, slugs: list[str], total: int):
    order = committed(submit(payer_id, slugs, total))
    return order, start(payer_id, order.ref)


def test_race_R1_the_same_capture_three_times_at_once_confirms_once(observer):
    payer, slugs = make_world(events=2)
    order, payment = ordered(payer, slugs, 20000)
    body = capture(payment)
    results: list = []

    def one():
        try:
            results.append(deliver(body)())
        finally:
            connections.close_all()

    threads = [threading.Thread(target=one) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert results == [200, 200, 200], results
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
        == "PAID"
    )
    assert entries_of(observer, payer) == 2  # one per child
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_orderstatechange WHERE order_id = %s AND to_state = 'PAID'",
            [order.pk],
        )
        == 1
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_registration WHERE order_id = %s AND state = 'CONFIRMED'",
            [order.pk],
        )
        == 2
    )
    clean()


def test_race_R4_a_confirmation_holding_the_event_makes_a_checkout_wait_and_nothing_oversells(
    monkeypatch, observer
):
    payer, slugs = make_world(capacity=2)
    order, payment = ordered(payer, slugs, 10000)
    other = committed(lambda: make_participant().pk)
    results = pause_race(
        monkeypatch,
        observer,
        deliver(capture(payment)),
        submit(other, slugs, 10000),
        owner=locks,
        name="after_events_locked",
    )
    assert results["first"][1] == 200 and results["second"][1].state == "AWAITING_PAYMENT"
    row = observer.execute(
        "SELECT places_taken, places_reserved, capacity_limit FROM events_registerableevent WHERE slug = %s",
        [slugs[0]],
    ).fetchone()
    assert tuple(row) == (1, 1, 2)  # taken + reserved never exceeds the limit
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
        == "PAID"
    )
    clean()


def test_race_R6_a_confirmation_holding_the_balance_makes_the_same_payers_zero_total_checkout_wait(
    monkeypatch, observer
):
    payer, slugs = make_world(events=1)
    paid_order, payment = ordered(payer, slugs, 10000)
    free_event = committed(lambda: _free_event())
    results = pause_race(
        monkeypatch,
        observer,
        deliver(capture(payment)),
        submit(payer, [free_event], 0),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["first"][1] == 200  # the capture
    assert results["second"][1].state == "PAID"  # the zero-total checkout, after it
    assert entries_of(observer, payer) == 2  # 25 for the paid event, 7 for the free one
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [paid_order.pk])
        == "PAID"
    )
    clean()


def _free_event() -> str:
    with transaction.atomic():
        return make_event(fee=0, base_coin_reward=7).slug


def test_race_R8_a_suspension_after_the_capture_started_waits_and_the_reward_is_never_posted_to_a_suspended_account(
    monkeypatch, observer
):
    payer, slugs = make_world()
    order, payment = ordered(payer, slugs, 10000)

    def suspend():
        with transaction.atomic():
            account = Account.objects.select_for_update().get(pk=payer)  # the real suspension's FOR UPDATE
            Account.objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)
        return True

    results = pause_race(
        monkeypatch, observer, deliver(capture(payment)), suspend, owner=locks, name="after_payer_locked"
    )
    assert results["first"][1] == 200 and results["second"][1] is True
    assert scalar(observer, "SELECT state FROM accounts_account WHERE id = %s", [payer]) == "SUSPENDED"
    assert entries_of(observer, payer) == 1  # capture first: CONFIRMED with its entry, then SUSPENDED
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE order_id = %s", [order.pk])
        == "CONFIRMED"
    )
    clean()


def test_race_R8b_a_suspension_before_the_capture_holds_the_registration_and_posts_nothing(observer):
    payer, slugs = make_world()
    order, payment = ordered(payer, slugs, 10000)

    def suspend():
        with transaction.atomic():
            Account.objects.select_for_update().get(pk=payer)
            Account.objects.filter(pk=payer).update(state=AccountState.SUSPENDED)

    committed(suspend)
    assert committed(deliver(capture(payment))) == 200
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
        == "PAID"
    )
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE order_id = %s", [order.pk])
        == "PENDING_TEAM_CONFIRMATION"
    )
    assert entries_of(observer, payer) == 0
    clean()


def test_race_R7_crossing_confirmations_over_two_shared_events_both_complete(observer):
    """P selects (E1, E2) and Q selects (E2, E1): the events are locked ascending by id, never in line-item
    order, so the two captures serialise at the first shared event and neither deadlocks."""
    _, slugs = make_world(events=2)
    p, q = committed(lambda: make_participant().pk), committed(lambda: make_participant().pk)
    order_p, payment_p = ordered(p, slugs, 20000)
    order_q, payment_q = ordered(q, list(reversed(slugs)), 20000)
    results: list = []

    def one(body):
        try:
            results.append(deliver(body)())
        finally:
            connections.close_all()

    threads = [threading.Thread(target=one, args=(capture(x),)) for x in (payment_p, payment_q)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert results == [200, 200], results
    for order in (order_p, order_q):
        assert (
            scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
            == "PAID"
        )
    clean()


def test_race_R9_a_gateway_failure_holding_the_order_makes_the_expiry_job_skip_and_one_outcome_remains(
    monkeypatch, observer
):
    from apps.registrations import expiry

    payer, slugs = make_world()
    order, payment = ordered(payer, slugs, 10000)
    body = sim.event_body(
        event="order.failed",
        order_id=payment.gateway_order_id,
        receipt=payment.ref,
        amount=payment.amount_paise,
        event_id=f"evt_{uuid.uuid4().hex[:12]}",
    )
    results = pause_race(
        monkeypatch,
        observer,
        deliver(body),
        lambda: expiry.expire_order(order_id=order.pk, correlation_id=uuid.uuid4()),
        owner=locks,
        name="after_order_locked",
        second_blocks=False,
    )
    assert results["first"][1] == 200 and results["second"][1] is False  # the job skipped the busy order
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
        == "FAILED"
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_orderstatechange WHERE order_id = %s AND to_state = 'FAILED'",
            [order.pk],
        )
        == 1
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_registration WHERE order_id = %s AND state = 'VOID'",
            [order.pk],
        )
        == 1
    )
    clean()


def test_race_R10_apply_missed_against_the_late_webhook_for_the_same_capture_gives_one_transition(observer):
    from apps.payments import reconcile

    payer, slugs = make_world(events=2)
    order, payment = ordered(payer, slugs, 20000)
    admin = committed(lambda: _admin())
    sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id="pay_r10_same")
    body = sim.event_body(
        event="payment.captured",
        order_id=payment.gateway_order_id,
        payment_id="pay_r10_same",
        receipt=payment.ref,
        amount=payment.amount_paise,
        event_id=f"evt_{uuid.uuid4().hex[:12]}",
    )
    outcomes: list = []

    def apply():
        try:
            try:
                reconcile.apply_missed(
                    payment_ref=payment.ref, actor_id=admin, correlation_id=uuid.uuid4(), reason="missed"
                )
                outcomes.append("applied")
            except Exception as exc:  # noqa: BLE001  # the loser may be refused (the payment is no longer open)
                outcomes.append(type(exc).__name__)
        finally:
            connections.close_all()

    def hook():
        try:
            outcomes.append(deliver(body)())
        finally:
            connections.close_all()

    threads = [threading.Thread(target=apply), threading.Thread(target=hook)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
        == "PAID"
    ), outcomes
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_orderstatechange WHERE order_id = %s AND to_state = 'PAID'",
            [order.pk],
        )
        == 1
    )
    assert entries_of(observer, payer) == 2  # one entry per child, whichever path won
    clean()


def _admin() -> int:
    from apps.accounts.models import Role, SecurityState
    from tests_committed.race import new_staff

    return new_staff(Role.ADMIN, security_state=SecurityState.NONE)


def test_race_R11_a_reward_change_waiting_behind_the_confirmation_never_splits_coins_and_the_stored_amount(
    monkeypatch, observer
):
    payer, slugs = make_world(reward=25)
    order, payment = ordered(payer, slugs, 10000)

    def change_reward():
        from apps.events.models import RegisterableEvent

        with transaction.atomic():  # the Admin's PATCH takes the event row too
            RegisterableEvent.objects.filter(slug=slugs[0]).update(base_coin_reward=80)
        return True

    results = pause_race(
        monkeypatch,
        observer,
        deliver(capture(payment)),
        change_reward,
        owner=locks,
        name="after_events_locked",
    )
    assert results["first"][1] == 200 and results["second"][1] is True
    awarded = scalar(
        observer, "SELECT base_coins_awarded FROM registrations_registration WHERE order_id = %s", [order.pk]
    )
    posted = scalar(
        observer,
        "SELECT amount FROM ledger_ledgerentry WHERE participant_id = %s AND type = 'REGISTRATION_REWARD'",
        [payer],
    )
    assert awarded == posted == 25  # the confirmation held the event first: the old value, consistently
    clean()


def test_race_R3_a_capture_holding_the_event_makes_the_same_payers_new_checkout_wait_and_one_outcome_remains(
    monkeypatch, observer
):
    """The payer's own lapsed order (hold passed) is confirmed-or-expired by the capture while the payer submits
    a new checkout for the shared event: one outcome, no deadlock."""
    from tests.registrations.helpers import lapse

    payer, slugs = make_world()
    order, payment = ordered(payer, slugs, 10000)

    def back_date():
        from apps.registrations.models import RegistrationOrder

        with transaction.atomic():
            lapse(RegistrationOrder.objects.get(pk=order.pk))

    committed(back_date)
    results = pause_race(
        monkeypatch,
        observer,
        deliver(capture(payment)),
        submit(payer, slugs, 10000),
        owner=locks,
        name="after_events_locked",
    )
    assert results["first"][1] == 200 and results["second"][1].state == "AWAITING_PAYMENT"
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
        == "EXPIRED"
    )
    assert entries_of(observer, payer) == 0  # the late capture was never applied
    clean()


def test_race_R5_a_confirmation_holding_the_balance_makes_the_payers_own_posting_wait_and_the_ledger_stays_clean(
    monkeypatch, observer
):
    from apps.ledger import engine
    from apps.ledger import verify as ledger_verify
    from apps.ledger.sources import Source
    from apps.ledger.types import EntryType

    sources_register()
    payer, slugs = make_world(reward=25)
    order, payment = ordered(payer, slugs, 10000)

    def own_posting():
        with transaction.atomic():
            session = engine.lock(participants=[payer], actor=engine.Actor.system())
            session.credit(
                participant=payer,
                type=EntryType.QUEST_REWARD,
                amount=3,
                source=Source("probe", "r5"),
                correlation_id=uuid.uuid4(),
            )
        return True

    results = pause_race(
        monkeypatch,
        observer,
        deliver(capture(payment)),
        own_posting,
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["first"][1] == 200 and results["second"][1] is True
    assert scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [payer]) == 28
    assert committed(ledger_verify.problems) == []
    clean()


def sources_register() -> None:
    from apps.ledger import sources

    sources.register("probe", "A test-only business event")


def test_race_R12_a_lock_timeout_behind_a_held_event_row_is_a_503_and_the_receipt_stays_for_the_retry(
    monkeypatch, observer
):
    from apps.payments import processing

    payer, slugs = make_world()
    order, payment = ordered(payer, slugs, 10000)
    release, held = threading.Event(), threading.Event()

    def holder():
        try:
            with transaction.atomic():
                with connections["default"].cursor() as cursor:
                    cursor.execute(
                        "SELECT id FROM events_registerableevent WHERE slug = %s FOR NO KEY UPDATE",
                        [slugs[0]],
                    )
                held.set()
                release.wait(30)
        finally:
            connections.close_all()

    thread = threading.Thread(target=holder)
    thread.start()
    assert held.wait(20)
    monkeypatch.setattr(processing, "LOCK_TIMEOUT_SECONDS", 0.2)
    body = capture(payment)
    try:
        with pytest.raises(OperationalError):  # 55P03: the view answers 503 and the receipt stays RECEIVED
            committed(deliver(body))
    finally:
        release.set()
        thread.join(30)
    assert scalar(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "PENDING"
    assert (
        scalar(observer, "SELECT outcome FROM payments_webhookreceipt WHERE payment_id = %s", [payment.pk])
        == "RECEIVED"
    )
    assert committed(deliver(body)) == 200  # the gateway's retry
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
        == "PAID"
    )
    clean()


def test_race_R13_concurrent_delivery_of_confirmation_email_sends_once_with_qr_attachment(
    monkeypatch, observer
):
    """4.6b2 R13: two email workers racing to deliver the same `registration_confirmed` row send one
    message with its PNG QR attachment and mark `EmailLog` `SENT` once (`attempts = 1`)."""
    from django.core import mail

    from apps.notifications import service as notifications_service
    from apps.notifications import tasks as notifications_tasks

    monkeypatch.setattr(notifications_tasks.dispatch_email, "delay", lambda *a, **kw: None)
    payer, slugs = make_world()
    order, payment = ordered(payer, slugs, 10000)
    assert committed(deliver(capture(payment))) == 200

    row = observer.execute(
        "SELECT id, state FROM notifications_emaillog "
        "WHERE account_id = %s AND template = 'registration_confirmed'",
        [payer],
    ).fetchone()
    assert row is not None and row[1] == "PENDING"
    email_id = row[0]

    barrier = threading.Barrier(2)
    outcomes: list = []

    def worker():
        try:
            barrier.wait(timeout=10)
            outcomes.append(
                notifications_service.deliver(email_id, now=timezone.now() + timedelta(seconds=1))
            )
        finally:
            connections.close_all()

    mail.outbox.clear()
    threads = [threading.Thread(target=worker), threading.Thread(target=worker)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(outcomes) == 2
    assert sorted(o for o in outcomes if o is not None) == ["SENT"]
    assert len(mail.outbox) == 1
    assert len(mail.outbox[0].attachments) == 1
    filename, content, mimetype = mail.outbox[0].attachments[0]
    assert filename.startswith("qr-RG-") and filename.endswith(".png") and mimetype == "image/png"
    assert content.startswith(b"\x89PNG\r\n\x1a\n")
    assert scalar(observer, "SELECT state FROM notifications_emaillog WHERE id = %s", [email_id]) == "SENT"
    assert scalar(observer, "SELECT attempts FROM notifications_emaillog WHERE id = %s", [email_id]) == 1
    clean()
