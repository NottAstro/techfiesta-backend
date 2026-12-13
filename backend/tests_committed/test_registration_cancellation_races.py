# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Event cancellation under concurrency, on real worker connections that commit (slice 4.6d1 CP-1; plan 4.6d
section 13.1, races R3 and R4). Run as its own session: `pytest tests_committed`.

R3 the marker against a checkout of the event; R4 the marker against `open_market`. Thread `first` (the marker)
pauses right after it has taken the event's gate (G8g), while it holds the event row (G8) and the gate; `second`
must be seen blocked by it. After the marker commits the second operation is refused, so no registration can be
created, and no market can open, on a cancelled event.

MUTATIONS (outcomes recorded in the slice record, never claimed before they are run): R3, remove the G8 re-read
of `cancelled_at` in the checkout (`evaluate._first_problem`): an order is created on the cancelled event; R4,
remove the gate lock from `open_market`: an OPEN market survives the marker."""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction

from apps.accounts.models import Account
from apps.core.errors import ApiError
from apps.events import blockers, cancellation
from apps.events import locks as event_locks
from apps.events.models import RegisterableEvent
from apps.predictions import service as market_service
from tests.predictions.helpers import market_data
from tests.registrations.helpers import make_event, make_participant
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-REG-35", "FR-PRD-7", scope="infrastructure"),
]


def scalar(observer, sql: str, params=()):
    return observer.execute(sql, params).fetchone()[0]


@pytest.fixture(autouse=True)
def _no_kick():
    """The marker's on-commit kick runs the cascade at once in tests (eager Celery). The races drive the cascade
    by hand, so the kick is taken off for the test and put back after it."""
    cancellation.unregister(event_cancellation.kick)
    yield
    cancellation.register_after_commit(event_cancellation.kick)


_MADE: list[int] = []  # the events this module committed: their rows go at the end of each test


@pytest.fixture(autouse=True)
def cleanup(observer):
    """The markets and events these races commit go again, so a later module's cleanup of the events tables
    meets no foreign key from them (the 4.10 races do the same). Only this module's events are removed:
    registrations of other modules can never be deleted."""
    yield
    ids = list(_MADE)
    _MADE.clear()
    if not ids:
        return
    observer.execute("SET lock_timeout = '15s'")
    with observer.transaction():
        for table in ("predictions_stake", "predictions_outcome", "predictions_market"):
            observer.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
        observer.execute(
            "DELETE FROM predictions_stake WHERE market_id IN (SELECT id FROM predictions_market WHERE event_id = ANY(%s))",
            [ids],
        )
        observer.execute("DELETE FROM predictions_market WHERE event_id = ANY(%s)", [ids])
        observer.execute(
            "DELETE FROM predictions_outcome WHERE market_id NOT IN (SELECT id FROM predictions_market)"
        )
        observer.execute("SET CONSTRAINTS ALL IMMEDIATE")
        for table in ("predictions_stake", "predictions_outcome", "predictions_market"):
            observer.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")
    with observer.transaction():
        observer.execute("SET CONSTRAINTS ALL DEFERRED")
        for table in (
            "events_eventprerequisite",
            "events_eventslugalias",
            "events_eventconfigversion",
            "events_eventgate",
        ):
            observer.execute(f"DELETE FROM {table} WHERE event_id = ANY(%s)", [ids])
        observer.execute("DELETE FROM events_registerableevent WHERE id = ANY(%s)", [ids])


def _event() -> tuple[int, str, int]:
    def make():
        with transaction.atomic():
            e = make_event(fee=10000)
        return e.pk, e.slug, e.version

    made = committed(make)
    _MADE.append(made[0])
    return made


def _cancel(admin: int, event_pk: int, slug: str, version: int):
    def run():
        outcome = cancellation.cancel_event(
            event_pk,
            {"reason": "Venue lost", "confirm": slug, "expected_version": version},
            actor=Account.objects.get(pk=admin),
            correlation_id=uuid.uuid4(),
        )
        return "cancelled" if not outcome.replayed else "replayed"

    return run


def test_r3_a_checkout_waits_for_the_marker_and_is_then_refused(monkeypatch, observer):
    from apps.registrations import checkout, selection

    admin = active_admin()
    event_pk, slug, version = _event()
    payer = committed(lambda: make_participant().pk)

    def submit():
        try:
            checkout.submit(
                payer_id=payer,
                entries=selection.Selection((selection.Entry(slug, None),), 10000),
                request_key=f"race-{uuid.uuid4().hex[:20]}",
                correlation_id=uuid.uuid4(),
            )
        except ApiError as refused:
            return ("refused", refused.status, [b["code"] for b in refused.extra.get("blocking", [])])
        return ("created",)

    results = pause_race(
        monkeypatch,
        observer,
        _cancel(admin, event_pk, slug, version),
        submit,
        owner=blockers,
        name="lock_gate_for_check",
    )
    assert results["first"][1] == "cancelled"
    assert results["second"][1] == ("refused", 409, ["REGISTRATION_CLOSED"])
    # never a reservation or a registration created after the marker
    assert (
        scalar(
            observer, "SELECT count(*) FROM registrations_capacityreservation WHERE event_id = %s", [event_pk]
        )
        == 0
    )
    assert (
        scalar(observer, "SELECT count(*) FROM registrations_registration WHERE event_id = %s", [event_pk])
        == 0
    )
    assert scalar(
        observer, "SELECT cancelled_at IS NOT NULL FROM events_registerableevent WHERE id = %s", [event_pk]
    )


def test_r4_a_market_cannot_open_while_the_marker_holds_the_gate_and_is_refused_after(monkeypatch, observer):
    admin = active_admin()
    event_pk, slug, version = _event()

    def draft():
        with transaction.atomic():
            return market_service.create_market(
                actor_id=admin,
                data=market_data(RegisterableEvent.objects.get(pk=event_pk)),
                correlation_id=uuid.uuid4(),
            ).market

    market = committed(draft)

    def open_it():
        try:
            market_service.open_market(
                actor_id=admin, ref=market.ref, revision=market.revision, correlation_id=uuid.uuid4()
            )
        except ApiError as refused:
            return ("refused", refused.status, refused.errors.get("event", ""))
        return ("opened",)

    results = pause_race(
        monkeypatch,
        observer,
        _cancel(admin, event_pk, slug, version),
        open_it,
        owner=blockers,
        name="lock_gate_for_check",
    )
    assert results["first"][1] == "cancelled"
    assert results["second"][1] == ("refused", 409, "This event has been cancelled.")
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM predictions_market WHERE event_id = %s AND state = 'OPEN'",
            [event_pk],
        )
        == 0
    )
    assert scalar(observer, "SELECT state FROM predictions_market WHERE id = %s", [market.pk]) == "DRAFT"


# --- CP-2 and CP-3: the registrations half (plan 4.6d section 13.1, races R1, R2, R5 to R8) -------------------------
#
# Every race builds NEW participants and events (registration rows can never be deleted) through committed worker
# connections, pays through the real checkout, initiation and a signed fake-gateway delivery, and ends with the
# registration and ledger verifiers clean. MUTATIONS (expected, never claimed before they are run): R1, take the
# order lock out of the direct cancel: it cancels while AWAITING and the capture then reports ORDER_INCONSISTENT;
# R2, remove the state re-read: `events_event_counters_nonneg` refuses the second place release; R6, remove
# `ledger.lock` from the unit: `LedgerMisuse`; R7, remove the completion re-count: completion is stamped with a
# live row and `registrations_verify` reports it.

from django.db.backends.signals import connection_created  # noqa: E402

from apps.ledger import locks as ledger_locks  # noqa: E402
from apps.payments import clock, initiation, webhook  # noqa: E402
from apps.payments.adapters import fake_simulator as sim  # noqa: E402
from apps.payments.models import Payment  # noqa: E402
from apps.registrations import cancellation as reg_cancellation  # noqa: E402
from apps.registrations import checkout as reg_checkout  # noqa: E402
from apps.registrations import event_cancellation, locks  # noqa: E402
from apps.registrations import selection as payload  # noqa: E402
from apps.registrations import verify as reg_verify  # noqa: E402


@pytest.fixture(autouse=True)
def _gateway_and_timeouts():
    sim.reset()

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)
    sim.reset()


def _world(*, reward: int = 25, events: int = 1, fee: int = 10000):
    def make():
        from apps.ledger import sources

        sources.register("probe", "A test-only business event")
        with transaction.atomic():
            evs = [make_event(fee=fee, base_coin_reward=reward) for _ in range(events)]
            payer = make_participant()
        return payer.pk, [e.pk for e in evs], [e.slug for e in evs]

    return committed(make)


def _order(payer: int, slugs: list[str], total: int):
    def run():
        return reg_checkout.submit(
            payer_id=payer,
            entries=payload.Selection(tuple(payload.Entry(s, None) for s in slugs), total),
            request_key=f"race-{uuid.uuid4().hex[:20]}",
            correlation_id=uuid.uuid4(),
        ).order

    return committed(run)


def _initiate(payer: int, ref: str) -> Payment:
    def run():
        return initiation.initiate(
            payer=Account.objects.get(pk=payer),
            target_type="REGISTRATION_ORDER",
            target_ref=ref,
            key=f"key-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        ).payment.pk

    return Payment.objects.get(pk=committed(run))


def _capture(payment: Payment) -> bytes:
    return sim.event_body(
        event="payment.captured",
        order_id=payment.gateway_order_id,
        payment_id=f"pay_{uuid.uuid4().hex[:14]}",
        receipt=payment.ref,
        amount=payment.amount_paise,
        event_id=f"evt_{uuid.uuid4().hex[:12]}",
    )


def _deliver(body: bytes):
    return lambda: (
        webhook.receive(
            body=body,
            headers=sim.signed_headers(body, timestamp=int(clock.now().timestamp())),
            address="203.0.113.7",
        ).status
    )


def _paid(payer: int, slugs: list[str], total: int) -> list[str]:
    """Pay an order for real; the registration refs, one per slug."""
    order = _order(payer, slugs, total)
    payment = _initiate(payer, order.ref)
    assert committed(_deliver(_capture(payment))) == 200
    from apps.registrations.models import Registration

    return committed(
        lambda: list(
            Registration.objects.filter(order_id=order.pk).order_by("id").values_list("ref", flat=True)
        )
    )


def _cancel_marker(admin: int, event_pk: int):
    def run():
        event = RegisterableEvent.objects.get(pk=event_pk)
        return cancellation.cancel_event(
            event_pk,
            {"reason": "Venue lost", "confirm": event.slug, "expected_version": event.version},
            actor=Account.objects.get(pk=admin),
            correlation_id=uuid.uuid4(),
        )

    return committed(run)


def _direct(admin: int, ref: str, reason: str = "Disqualified."):
    def run():
        try:
            outcome = reg_cancellation.cancel_registration(
                ref, {"reason": reason}, actor=Account.objects.get(pk=admin), correlation_id=uuid.uuid4()
            )
        except ApiError as refused:
            return ("refused", refused.status, refused.errors.get("registration", ""))
        return ("ok", outcome.replayed, outcome.registration.state)

    return run


def _clean(*pids: int) -> None:
    from apps.ledger import verify as ledger_verify

    assert committed(reg_verify.problems) == []
    assert committed(ledger_verify.problems) == []
    if pids:
        assert committed(lambda: ledger_verify.problems(list(pids), strict_corrections=True)) == []


def test_r1_a_direct_cancel_waits_for_the_capture_of_the_same_order_and_then_cancels_the_paid_row(
    monkeypatch, observer
):
    admin = active_admin()
    payer, _, slugs = _world(reward=25)
    order = _order(payer, slugs, 10000)
    payment = _initiate(payer, order.ref)
    ref = scalar(observer, "SELECT ref FROM registrations_registration WHERE order_id = %s", [order.pk])
    results = pause_race(
        monkeypatch,
        observer,
        _deliver(_capture(payment)),
        _direct(admin, ref),
        owner=locks,
        name="after_events_locked",
    )
    assert results["first"][1] == 200
    # serial: the capture first (the cancel waited at G3, the payer's balance row), so it found a CONFIRMED row
    assert results["second"][1] == ("ok", False, "CANCELLED")
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = 'REVERSAL'",
            [payer],
        )
        == 1
    )
    assert scalar(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "SUCCESS"
    _clean(payer)


def test_r2_two_admins_cancel_one_registration_one_cancels_one_replays_one_reversal_one_place(
    monkeypatch, observer
):
    admin_a, admin_b = active_admin(), active_admin()
    payer, _, slugs = _world(reward=25)
    (ref,) = _paid(payer, slugs, 10000)
    results = pause_race(
        monkeypatch,
        observer,
        _direct(admin_a, ref),
        _direct(admin_b, ref),
        owner=event_locks,
        name="lock_event",
    )
    assert results["first"][1] == ("ok", False, "CANCELLED") and results["second"][1] == (
        "ok",
        True,
        "CANCELLED",
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_reversalrequest WHERE request_key = %s",
            [f"reg-cancel-{ref}"],
        )
        == 1
    )
    assert (
        scalar(
            observer,
            "SELECT places_taken FROM events_registerableevent e JOIN registrations_registration g ON g.event_id = e.id WHERE g.ref = %s",
            [ref],
        )
        == 0
    )
    assert scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [payer]) == 0
    _clean(payer)


def test_r5_a_crash_after_the_reversal_rolls_the_unit_back_and_the_rerun_reverses_exactly_once(
    monkeypatch, observer
):
    admin = active_admin()
    payer, (event_pk,), slugs = _world(reward=25)
    (ref,) = _paid(payer, slugs, 10000)
    _cancel_marker(admin, event_pk)
    calls: list[int] = []

    def crash():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the worker died after the reversal, before the commit")

    monkeypatch.setattr(event_cancellation, "after_unit", crash)
    first = committed(event_cancellation.run)
    assert first["errors"] == 1 and first["cancelled"] == 0
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE ref = %s", [ref]) == "CONFIRMED"
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_reversalrequest WHERE request_key = %s",
            [f"reg-cancel-{ref}"],
        )
        == 0
    )
    event_cancellation._FAILED.clear()  # the failure backoff (review F3) would hold the row for ten minutes
    second = committed(event_cancellation.run)
    assert second["cancelled"] == 1 and second["completed"] == 1
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_reversalrequest WHERE request_key = %s",
            [f"reg-cancel-{ref}"],
        )
        == 1
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = 'REVERSAL'",
            [payer],
        )
        == 1
    )
    _clean(payer)


def test_r6_the_cascade_against_the_participants_spend_never_goes_below_zero_and_records_the_shortfall(
    monkeypatch, observer
):
    from apps.ledger import engine
    from apps.ledger.sources import Source
    from apps.ledger.types import EntryType

    admin = active_admin()
    payer, (event_pk,), slugs = _world(reward=25)
    (ref,) = _paid(payer, slugs, 10000)
    _cancel_marker(admin, event_pk)

    def spend():
        with transaction.atomic():
            session = engine.lock(participants=[payer], actor=engine.Actor.system())
            session.debit(
                participant=payer,
                type=EntryType.CHALLENGE_ACCEPT_FEE,
                amount=10,
                source=Source("probe", f"s{uuid.uuid4().hex[:8]}"),
                correlation_id=uuid.uuid4(),
            )
        return "spent"

    # the spend holds the participant's balance row; the cascade unit (SKIP LOCKED) leaves the row for later
    results = pause_race(
        monkeypatch,
        observer,
        spend,
        lambda: event_cancellation.run()["skipped"],
        owner=ledger_locks,
        name="after_balances_locked",
        second_blocks=False,
    )
    assert results["first"][1] == "spent" and results["second"][1] == 1
    assert committed(event_cancellation.run)["cancelled"] == 1
    request = observer.execute(
        "SELECT e.amount, e.balance_effect, e.shortfall FROM ledger_reversalrequest q JOIN ledger_ledgerentry e "
        "ON e.id = q.applied_entry_id WHERE q.request_key = %s",
        [f"reg-cancel-{ref}"],
    ).fetchone()
    assert request == (25, -15, 10)  # 15 recovered, 10 was spent: the shortfall is recorded
    assert scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [payer]) == 0
    _clean(payer)


def test_r7_the_order_unit_against_the_capture_leaves_no_live_row_and_completes_only_when_clean(
    monkeypatch, observer
):
    admin = active_admin()
    payer, (event_pk,), slugs = _world(reward=25)
    order = _order(payer, slugs, 10000)
    payment = _initiate(payer, order.ref)
    _cancel_marker(admin, event_pk)
    results = pause_race(
        monkeypatch,
        observer,
        _deliver(_capture(payment)),
        lambda: event_cancellation.run()["skipped"],
        owner=locks,
        name="after_order_locked",
        second_blocks=False,
    )
    assert results["first"][1] == 200 and results["second"][1] >= 1
    # the capture applied itself under the marker (H-h: no reward, row CANCELLED), so nothing is left live
    assert scalar(
        observer,
        "SELECT cancellation_completed_at IS NULL FROM events_registerableevent WHERE id = %s",
        [event_pk],
    )
    assert committed(event_cancellation.run)["completed"] == 1
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE order_id = %s", [order.pk])
        == "CANCELLED"
    )
    assert scalar(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "SUCCESS"
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = 'REGISTRATION_REWARD'",
            [payer],
        )
        == 0
    )
    _clean(payer)


def test_r8_two_cascade_workers_never_do_the_same_unit_twice(monkeypatch, observer):
    admin = active_admin()
    payer, (event_pk,), slugs = _world(reward=25)
    (ref,) = _paid(payer, slugs, 10000)
    _cancel_marker(admin, event_pk)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: event_cancellation.run()["cancelled"],
        lambda: event_cancellation.run()["cancelled"],
        owner=event_cancellation,
        name="after_unit",
        second_blocks=False,
    )
    assert results["first"][1] == 1 and results["second"][1] == 0  # the second skipped the busy unit
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_reversalrequest WHERE request_key = %s",
            [f"reg-cancel-{ref}"],
        )
        == 1
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'registration.cancelled' AND target_id = %s",
            [ref],
        )
        == 1
    )
    # the first worker finished its own run (cancelled, then completed); a later run finds nothing to do
    assert scalar(
        observer,
        "SELECT cancellation_completed_at IS NOT NULL FROM events_registerableevent WHERE id = %s",
        [event_pk],
    )
    assert committed(event_cancellation.run)["completed"] == 0
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'config.event_cancellation_completed' "
            "AND target_id = %s",
            [str(event_pk)],
        )
        == 1
    )
    _clean(payer)


def test_r7b_a_capture_waiting_behind_the_cascades_order_unit_is_a_late_capture_and_never_confirms(
    monkeypatch, observer
):
    """The other order of R7: the cascade's order unit holds the order first (it closes the payment and fails
    the order), so the capture that waits behind it finds a CANCELLED payment: a late capture, never applied."""
    admin = active_admin()
    payer, (event_pk,), slugs = _world(reward=25)
    order = _order(payer, slugs, 10000)
    payment = _initiate(payer, order.ref)
    _cancel_marker(admin, event_pk)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: event_cancellation.run()["orders_closed"],
        _deliver(_capture(payment)),
        owner=event_cancellation,
        name="after_unit",
    )
    assert results["first"][1] == 1 and results["second"][1] == 200  # the delivery is answered, not applied
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE id = %s", [order.pk])
        == "FAILED"
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = 'REGISTRATION_REWARD'",
            [payer],
        )
        == 0
    )
    assert committed(event_cancellation.run)["blocked"] == 0
    _clean(payer)


def test_r9_a_busy_marker_admin_with_no_balance_row_is_skipped_without_waiting(monkeypatch, observer):
    """Low #4: when the participant has no `ledger_balance` row yet and the marker Admin row is locked
    `FOR UPDATE`, the cascade unit skips non-blockingly instead of waiting on a `skip_locked=False` retry."""
    from datetime import timedelta

    from django.utils import timezone

    from apps.registrations import qr, refs
    from apps.registrations.models import (
        CapacityReservation,
        OrderLineItem,
        OrderStateChange,
        Registration,
        RegistrationOrder,
    )

    admin = active_admin()
    payer, (event_pk,), _ = _world(reward=0, fee=0)

    def seed_confirmed():
        with transaction.atomic():
            participant = Account.objects.get(pk=payer)
            event = RegisterableEvent.objects.get(pk=event_pk)
            now = timezone.now()
            order = RegistrationOrder.objects.create(
                ref=refs.new_order_ref(),
                payer=participant,
                state="PAID",
                total_amount=0,
                reservation_expires_at=now + timedelta(hours=1),
                created_at=now - timedelta(minutes=5),
                paid_at=now,
                settings_version_id=1,
                request_key=f"seed-{uuid.uuid4().hex[:16]}",
                request_hash="0" * 64,
                correlation_id=uuid.uuid4(),
            )
            reservation = CapacityReservation.objects.create(
                event=event,
                order=order,
                state="CONVERTED",
                places=1,
                expires_at=order.reservation_expires_at,
                created_at=order.created_at,
                resolved_at=now,
            )
            reg = Registration.objects.create(
                ref=refs.new_registration_ref(),
                event=event,
                participant=participant,
                order=order,
                capacity_reservation=reservation,
                state="CONFIRMED",
                is_paid=True,
                paid_at=now,
                confirmed_at=now,
                base_coins_awarded=0,
                qr_token=qr.new_token(),
                event_config_version=event.config_version,
            )
            OrderLineItem.objects.create(
                order=order,
                event=event,
                registration=reg,
                position=0,
                fee_amount=0,
                participation_mode=event.participation_mode,
                event_config_version=event.config_version,
            )
            OrderStateChange.objects.create(
                order=order,
                from_state=None,
                to_state="PAID",
                cause="ZERO_TOTAL",
                actor_type="PARTICIPANT",
                correlation_id=uuid.uuid4(),
            )
            RegisterableEvent.objects.filter(pk=event_pk).update(places_taken=1)
            return reg.ref

    ref = committed(seed_confirmed)
    assert scalar(observer, "SELECT count(*) FROM ledger_balance WHERE participant_id = %s", [payer]) == 0
    _cancel_marker(admin, event_pk)

    def hold_admin():
        with transaction.atomic():
            Account.objects.select_for_update().get(pk=admin)
            locks.after_payer_locked()
        return "held"

    results = pause_race(
        monkeypatch,
        observer,
        hold_admin,
        lambda: event_cancellation.run()["skipped"],
        owner=locks,
        name="after_payer_locked",
        second_blocks=False,
    )
    assert results["first"][1] == "held" and results["second"][1] == 1
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE ref = %s", [ref]) == "CONFIRMED"
    )
    after = committed(event_cancellation.run)
    assert after["cancelled"] == 1 and after["completed"] == 1
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE ref = %s", [ref]) == "CANCELLED"
    )
    _clean(payer)
