# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Registration orders against the payments core under concurrency (4.6a1 plan 14.1 races 6 and 8; adoption
section 2, C-5 and C-8), on real worker connections that commit. Run as its own session:
`pytest tests_committed`.

Probe transitions stand in for slice 4.6b's callbacks (`tests/registrations/payable_world.py`): the success
probe re-checks the hold like 4.6b must, and answers NotApplied for a lapsed one. Every race uses NEW participants
and events (payment and registration rows can never be deleted), and builds its own fixtures: this suite does not
load `tests/payments/conftest.py` or `tests/registrations/conftest.py`.

Race 6: the expiry job against a payment callback, both orders. Callback first: the job skips (SKIP LOCKED); the
success is NotApplied (the hold lapsed), the payment stays SUCCESS NOT_APPLIED, and the next job run expires the
order anyway (coordinator rule). Job first: the order and the payment end EXPIRED and the late capture is recorded
LATE_CAPTURE, never applied. C-8: at most one outcome callback per payment in either order.
Race 8: a lapsed order's late capture against a new checkout of its last place: the new checkout keeps the place.

MUTATIONS (expected, not yet run): removing the callback's re-check makes the order guard refuse EXPIRED -> PAID
(a 500); removing `SKIP LOCKED` from the job's order lock makes it wait and the timing assertion fail."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import transaction
from django.db.backends.signals import connection_created

from apps.accounts.models import Account
from apps.payments import clock, initiation, registry, webhook
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from apps.registrations import checkout, expiry, locks
from apps.registrations import selection as payload
from apps.registrations import verify as registration_verify
from tests.registrations import payable_world as pw
from tests.registrations.helpers import lapse, make_event, make_participant
from tests_committed.race import committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-REG-5c", "FR-PAY-11", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _world():
    pw.LOG.clear()
    pw.remove_probes()  # Deliberate change (4.6b1a): the REAL confirmation callbacks, no probes
    sim.reset()

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    handler = pw.LoggingPayable()
    with registry.override({handler.target_type: handler}):
        yield
    connection_created.disconnect(apply)
    pw.remove_probes()
    sim.reset()


def order_for(slug_or_event=None, *, fee: int = 10000, capacity: int | None = None):
    """(payer pk, order pk, order ref, event slug), all committed."""

    def make():
        with transaction.atomic():
            event = make_event(fee=fee, capacity=capacity) if slug_or_event is None else slug_or_event
            payer = make_participant()
        outcome = checkout.submit(
            payer_id=payer.pk,
            entries=payload.Selection((payload.Entry(event.slug, None),), fee),
            request_key=f"race-{uuid.uuid4().hex[:20]}",
            correlation_id=uuid.uuid4(),
        )
        return payer.pk, outcome.order.pk, outcome.order.ref, event.slug

    return committed(make)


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


def back_date(order_pk: int) -> None:
    from apps.registrations.models import RegistrationOrder

    def run():
        with transaction.atomic():
            lapse(RegistrationOrder.objects.get(pk=order_pk))

    committed(run)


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


def run_job(order_pk: int):
    return lambda: expiry.expire_order(order_id=order_pk, correlation_id=uuid.uuid4())


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def clean() -> None:
    assert committed(registration_verify.problems) == []


@pytest.mark.srs("FR-REG-5c", "FR-PAY-11", scope="infrastructure")
def test_race_6a_a_callback_holding_the_order_makes_the_job_skip_and_the_next_run_expires_the_order(
    monkeypatch, observer
):
    payer, order_pk, ref, _ = order_for()
    payment = start(payer, ref)
    back_date(order_pk)  # the hold has lapsed; the payment's own deadline has not
    results = pause_race(
        monkeypatch,
        observer,
        deliver(capture(payment)),
        run_job(order_pk),
        owner=locks,
        name="after_order_locked",
        second_blocks=False,
    )
    assert results["first"][1] == 200 and results["second"][1] is False  # the job skipped the busy order
    assert scalar(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "SUCCESS"
    assert (
        scalar(observer, "SELECT applied_outcome FROM payments_payment WHERE id = %s", [payment.pk])
        == "NOT_APPLIED"
    )
    # Deliberate change (4.6b1a, review H-1): the real callback expires the lapsed order in the same Tx-P, so
    # the order is EXPIRED at once and the next job run finds nothing to do.
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order_pk])
        == "EXPIRED"
    )
    assert committed(run_job(order_pk)) is False
    assert scalar(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "SUCCESS"
    assert len([r for r in pw.LOG if r[1] == payment.ref]) <= 1  # C-8: at most one outcome callback
    clean_problems = committed(registration_verify.problems)
    assert clean_problems == []


@pytest.mark.srs("FR-REG-5c", "FR-PAY-11", scope="infrastructure")
def test_race_6b_the_job_holding_the_order_makes_the_capture_wait_and_it_is_then_a_late_capture(
    monkeypatch, observer
):
    payer, order_pk, ref, _ = order_for()
    payment = start(payer, ref)
    back_date(order_pk)
    # Deliberate change (owner decision 16): the notice must also be late for the PAYMENT, or the job now
    # leaves the payment to it. Only the order can be back-dated, so the payments clock moves instead.
    real = clock.now
    monkeypatch.setattr(clock, "now", lambda: real() + timedelta(hours=1))
    results = pause_race(
        monkeypatch,
        observer,
        run_job(order_pk),
        deliver(capture(payment)),
        owner=locks,
        name="after_order_locked",
    )
    assert results["first"][1] is True and results["second"][1] == 200
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order_pk])
        == "EXPIRED"
    )
    assert scalar(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "EXPIRED"
    outcomes = [
        r[0]
        for r in observer.execute(
            "SELECT outcome FROM payments_webhookreceipt WHERE payment_id = %s", [payment.pk]
        ).fetchall()
    ]
    assert outcomes == ["LATE_CAPTURE"]
    assert [r for r in pw.LOG if r[0] == "success"] == []  # never applied
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'registration.order_expired' AND target_id = %s",
            [ref],
        )
        == 1
    )
    clean()


@pytest.mark.srs("FR-REG-13", scope="infrastructure")
def test_race_8_a_late_capture_never_takes_back_a_place_a_new_checkout_reserved(observer):
    event = committed(lambda: _committed_event(capacity=1))
    payer, order_pk, ref, slug = order_for(event, fee=10000, capacity=1)
    payment = start(payer, ref)
    back_date(order_pk)
    assert committed(run_job(order_pk)) is True  # the lapsed order expires; its payment is closed
    new_payer = committed(lambda: make_participant().pk)

    def checkout_again():
        return checkout.submit(
            payer_id=new_payer,
            entries=payload.Selection((payload.Entry(slug, None),), 10000),
            request_key=f"race-{uuid.uuid4().hex[:20]}",
            correlation_id=uuid.uuid4(),
        ).order.ref

    assert committed(checkout_again).startswith("OR-")
    assert committed(deliver(capture(payment))) == 200  # the late capture arrives afterwards
    assert scalar(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "EXPIRED"
    row = observer.execute(
        "SELECT places_taken, places_reserved FROM events_registerableevent WHERE slug = %s", [slug]
    ).fetchone()
    assert tuple(row) == (0, 1)  # the new checkout's place, untouched
    clean()


def _committed_event(*, capacity: int):
    with transaction.atomic():
        return make_event(fee=10000, capacity=capacity)
