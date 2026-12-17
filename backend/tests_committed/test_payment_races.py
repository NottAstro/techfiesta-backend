# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text)
"""The payments core under concurrency, on real worker connections that commit (4.5 plan section 12.1; reviews H-2,
H-3, M-4; adoption section 2, C-2, C-5, C-8). Run as its own session: `pytest tests_committed`.

Every race uses NEW participants and probe targets (payment rows can never be deleted), and builds its own fixtures:
this suite does not load `tests/payments/conftest.py`. The probe tables are created once, committed, in the race
database. Each race pauses worker `first` while it holds a lock and checks that `second` is blocked by it (or, for the
skip-locked job, finishes on its own), then releases it and checks one serial outcome and that nothing deadlocked.

IMPLEMENTED: races 1 and 2 (the same capture, three deliveries), 3 (webhook against the expiry job, both orders),
4 (webhook against `apply_missed`), 6, 7 (initiation), 8 (Tx2 against the expiry job), 9 (webhook against `close_open`,
both orders), 10 (lock order, no 40P01), 12 (the lock-timeout 503 and the reprocessing job). Race 5 is deterministic and
runs in `tests/payments/test_reconcile.py`; race 11 (a payable that posts coins) needs the ledger, which the payments
core never imports, and arrives with 4.6b.

MUTATIONS. Each mutation named below is EXPECTED to fail the race as described: none was run when this file was
written, and the slice record says which were run."""

from __future__ import annotations

import threading
import time
import traceback
import uuid

import pytest
from django.db import OperationalError, connection, connections
from django.db.backends.signals import connection_created
from django.test import Client

from apps.core.db.retry import sqlstate_of
from apps.core.errors import ApiError
from apps.payments import (
    api,
    clock,
    initiation,
    jobs,
    locking,
    processing,
    reconcile,
    registry,
    verify,
    webhook,
)
from apps.payments.adapters import fake
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from apps.payments.payables import Purpose
from tests.ledger.helpers import make_participant
from tests.payments import stub
from tests_committed.race import Pause, _run, blocked_by, committed

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-PAY-7", "FR-PAY-11", scope="infrastructure")]


def _probe_exists() -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('payments_probe_target') IS NOT NULL")
        return cursor.fetchone()[0]


@pytest.fixture(autouse=True)
def _world():
    """The probe tables (once), the stub registered for the race, a clean fake gateway, and a lock timeout that
    cannot hang a test."""
    if not committed(_probe_exists):  # another race module may have loaded this one under another name
        committed(stub.create_probe_tables)
    sim.reset()

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    with registry.override({stub.TARGET_TYPE: stub.StubPayable()}):
        yield
    connection_created.disconnect(apply)
    sim.reset()


# --- helpers ---------------------------------------------------------------------------------------------------


def new_payer() -> int:
    return committed(lambda: make_participant().pk)


def new_target(payer_id: int, *, deadline: float | None = None) -> int:
    return committed(lambda: stub.make_target(payer_id, expires_in_seconds=deadline))


def start(payer_id: int, target_id: int, key: str | None = None) -> Payment:
    """Initiate through the service, on a worker connection that commits: a PENDING payment."""

    def run():
        from apps.accounts.models import Account

        result = initiation.initiate(
            payer=Account.objects.get(pk=payer_id),
            target_type=stub.TARGET_TYPE,
            target_ref=f"TP-{target_id}",
            key=key or f"key-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        )
        return result.payment.pk

    pk = committed(run)
    return Payment.objects.get(pk=pk)


def capture_body(payment: Payment, *, payment_id: str | None = None, event_id: str | None = None) -> bytes:
    return sim.event_body(
        event="payment.captured",
        order_id=payment.gateway_order_id,
        payment_id=payment_id
        or f"pay_{uuid.uuid4().hex[:14]}",  # unique: committed rows persist across races
        receipt=payment.ref,
        amount=payment.amount_paise,
        event_id=event_id or f"evt_{uuid.uuid4().hex[:12]}",
    )


def deliver(body: bytes):
    """One webhook through the service on this thread's connection; returns the HTTP-equivalent status."""
    return lambda: (
        webhook.receive(
            body=body,
            headers=sim.signed_headers(body, timestamp=int(clock.now().timestamp())),
            address="203.0.113.7",
        ).status
    )


def state_of(observer, payment: Payment) -> str:
    return observer.execute("SELECT state FROM payments_payment WHERE id = %s", [payment.pk]).fetchone()[0]


def outcomes(observer, payment: Payment) -> list[str]:
    rows = observer.execute(
        "SELECT outcome FROM payments_webhookreceipt WHERE payment_id = %s ORDER BY id", [payment.pk]
    )
    return [row[0] for row in rows.fetchall()]


def callbacks(observer, payment: Payment, event: str) -> int:
    return observer.execute(
        "SELECT count(*) FROM payments_probe_log WHERE event = %s AND payment_ref = %s", [event, payment.ref]
    ).fetchone()[0]


def run_many(*fns) -> dict:
    """Workers released together by a barrier; each result, or its error, by index."""
    out: dict = {}
    barrier = threading.Barrier(len(fns), timeout=10)

    def worker(index, fn):
        try:
            barrier.wait()
            out[index] = ("ok", fn())
        except ApiError as refused:
            out[index] = ("refused", refused.status, refused.errors)
        except BaseException as exc:  # noqa: BLE001  (reported to the test)
            out[index] = ("error", repr(exc), traceback.format_exc())
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(i, fn), name=f"w{i}") for i, fn in enumerate(fns)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(40)
    assert not any(t.is_alive() for t in threads), out
    errors = {i: r for i, r in out.items() if r[0] == "error"}
    assert not errors, errors
    return out


def all_clean() -> None:
    assert committed(verify.problems) == []


# --- Races 1 and 2: the same capture, delivered three times at once (AT-PAY-04, FR-PAY-7) ---------------------


@pytest.mark.srs("AT-PAY-04", "FR-PAY-7", "FR-API-23", "infrastructure", scope="infrastructure")
def test_race_1_the_same_webhook_three_times_at_once_gives_one_success_and_one_callback(observer):
    """Mutation (expected, not yet run): with the state re-check under the lock removed the second Tx-P meets the
    guard trigger (a 500), so the statuses are not all 200."""
    payer = new_payer()
    payment = start(payer, new_target(payer))
    body = capture_body(payment)
    results = run_many(deliver(body), deliver(body), deliver(body))
    assert [r[1] for r in results.values()] == [200, 200, 200]
    assert state_of(observer, payment) == "SUCCESS" and outcomes(observer, payment) == ["APPLIED"]
    assert callbacks(observer, payment, "success") == 1
    all_clean()


@pytest.mark.srs("AT-PAY-04", "FR-PAY-7", "infrastructure", scope="infrastructure")
def test_race_2_two_event_types_for_one_capture_have_one_effect_and_the_other_is_a_duplicate(observer):
    payer = new_payer()
    payment = start(payer, new_target(payer))
    same = f"pay_{uuid.uuid4().hex[:14]}"
    one, two = capture_body(payment, payment_id=same), capture_body(payment, payment_id=same)
    run_many(deliver(one), deliver(two))
    assert sorted(outcomes(observer, payment)) == ["APPLIED", "DUPLICATE"]
    assert callbacks(observer, payment, "success") == 1
    all_clean()


# --- Race 3: a late capture against the expiry job, both orders (H-2, C-5) --------------------------------------


def _lapsed(observer):
    payer = new_payer()
    target = new_target(payer, deadline=1.0)
    payment = start(payer, target)
    time.sleep(1.4)  # the target's own deadline (and so the payment's) has passed
    return payer, target, payment


@pytest.mark.srs("AT-PAY-05", "FR-PAY-11", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize("job_first", [True, False])
def test_race_3_a_late_capture_and_the_expiry_job_end_in_one_state_whichever_holds_the_locks_first(
    monkeypatch, observer, job_first
):
    """Mutation (expected, not yet run): with the job's re-check removed the guard trigger refuses (the error
    count is 1), so `report.errors == 0` fails."""
    _, target, payment = _lapsed(observer)
    body = capture_body(payment)
    pause = Pause()
    original = locking.lock_payment

    def paused(payment_id, *, skip_locked):
        row = original(payment_id, skip_locked=skip_locked)
        pause.stop()
        return row

    monkeypatch.setattr(locking, "lock_payment", paused)
    report = {}

    def job():
        report["done"] = jobs.expire_due()
        return report["done"]

    first, second = (job, deliver(body)) if job_first else (deliver(body), job)
    results = _run(
        pause,
        first,
        second,
        second_waits=(lambda: blocked_by(observer, pause.pid)) if job_first else None,  # the job never waits
        what="lock_payment",
    )
    monkeypatch.setattr(locking, "lock_payment", original)
    assert (results["first"][0], results["second"][0]) == ("ok", "ok")
    if not job_first:
        assert jobs.expire_due().errors == 0  # webhook first: the job found nothing left to do
    elif results["first"][1].errors:
        raise AssertionError("the expiry job reported an error")
    assert state_of(observer, payment) == "EXPIRED" and outcomes(observer, payment) == ["LATE_CAPTURE"]
    assert callbacks(observer, payment, "success") == 0 and callbacks(observer, payment, "expired") == 1
    all_clean()


# --- Race 4: a webhook against an Admin's apply_missed (OQ-P1) -------------------------------------------------


@pytest.mark.srs("FR-PAY-7", "infrastructure", scope="infrastructure")
def test_race_4_a_webhook_and_apply_missed_for_one_capture_give_one_transition_and_one_callback(observer):
    """Mutation (expected, not yet run): `apply_missed` writing the state directly would run `on_success` twice
    (and the AST guard `tests/payments/test_no_participant_success.py` fails first)."""
    from apps.accounts.models import Account, Role

    payer = new_payer()
    payment = start(payer, new_target(payer))
    admin = committed(
        lambda: (
            Account.objects.create_staff_account(
                f"race-{uuid.uuid4().hex[:8]}@example.com", full_name="Race", role=Role.ADMIN
            ).pk
        )
    )
    committed(lambda: Account.objects.filter(pk=admin).update(security_state="NONE"))
    both = f"pay_{uuid.uuid4().hex[:14]}"
    captured = sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id=both)
    assert captured.gateway_payment_id == both
    body = capture_body(payment, payment_id=both)

    def apply():
        try:
            return reconcile.apply_missed(
                payment_ref=payment.ref, actor_id=admin, correlation_id=uuid.uuid4(), reason="race"
            ).outcome
        except ApiError as refused:  # the webhook won: the payment is no longer open
            return refused.status

    results = run_many(deliver(body), apply)
    assert results[0][1] == 200 and results[1][1] in ("APPLIED", "DUPLICATE", 409)
    assert state_of(observer, payment) == "SUCCESS" and callbacks(observer, payment, "success") == 1
    all_clean()


# --- Races 6 and 7: initiation (FR-API-6, FR-PAY-3e) -----------------------------------------------------------


def _initiate_as(payer_id: int, target_id: int, key: str):
    def run():
        from apps.accounts.models import Account

        return initiation.initiate(
            payer=Account.objects.get(pk=payer_id),
            target_type=stub.TARGET_TYPE,
            target_ref=f"TP-{target_id}",
            key=key,
            correlation_id=uuid.uuid4(),
        )

    return run


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
def test_race_6_initiation_twice_with_one_key_gives_one_payment_one_gateway_order_and_one_replay(observer):
    """Mutation (expected, not yet run): with the pre-check removed it still converges; with the pre-check AND
    the constraint mapping removed, a 500."""
    payer = new_payer()
    target = new_target(payer)
    key = f"key-{uuid.uuid4().hex[:16]}"
    results = run_many(_initiate_as(payer, target, key), _initiate_as(payer, target, key))
    # Whichever connection wins the target lock creates the payment. The other either replays it, or, if it
    # arrives while the winner's gateway call holds the order-request lease, is told to retry (409 on the key).
    done = [r[1] for r in results.values() if r[0] == "ok"]
    busy = [r for r in results.values() if r[0] == "refused"]
    assert len(done) + len(busy) == 2 and [p.replayed for p in done].count(False) == 1
    assert all(r[1] == 409 and "idempotency_key" in r[2] for r in busy)
    again = committed(_initiate_as(payer, target, key))  # the retry replays the one payment
    assert again.replayed is True and {again.payment.ref} == {p.payment.ref for p in done}
    assert (
        observer.execute("SELECT count(*) FROM payments_payment WHERE target_id = %s", [target]).fetchone()[0]
        == 1
    )
    assert len(fake._MEMORY["orders"]) == 1  # one gateway order
    assert Payment.objects.get(target_id=target).state == "PENDING"
    all_clean()


@pytest.mark.srs("FR-API-6", "FR-PAY-3e", "infrastructure", scope="infrastructure")
def test_race_7_initiation_with_two_keys_for_one_target_gives_one_201_and_one_409_on_target(observer):
    """Mutation (expected, not yet run): with the open-payment check removed `pay_one_open` refuses (a 409
    through the mapping); with the mapping removed too, a 500."""
    payer = new_payer()
    target = new_target(payer)
    results = run_many(
        _initiate_as(payer, target, f"key-{uuid.uuid4().hex[:16]}"),
        _initiate_as(payer, target, f"key-{uuid.uuid4().hex[:16]}"),
    )
    kinds = sorted(r[0] for r in results.values())
    assert kinds == ["ok", "refused"]
    refused = next(r for r in results.values() if r[0] == "refused")
    assert refused[1] == 409 and "target" in refused[2]
    assert (
        observer.execute("SELECT count(*) FROM payments_payment WHERE target_id = %s", [target]).fetchone()[0]
        == 1
    )
    all_clean()


# --- Race 8: Tx2 against the expiry job while create_order is in flight ---------------------------------------


@pytest.mark.srs("FR-PAY-11", "FR-PAY-8", "infrastructure", scope="infrastructure")
def test_race_8_tx2_after_the_job_expired_the_payment_reports_expired_and_never_pending(
    monkeypatch, observer
):
    payer = new_payer()
    target = new_target(payer, deadline=1.0)

    real = fake.FakeAdapter.create_order

    def slow_create(self, **kwargs):
        order = real(self, **kwargs)
        time.sleep(1.4)  # the deadline passes while the order is being created
        assert jobs.expire_due().done >= 1  # the job expires the INITIATED payment (and any left over)
        return order

    monkeypatch.setattr(fake.FakeAdapter, "create_order", slow_create)
    result = committed(_initiate_as(payer, target, f"key-{uuid.uuid4().hex[:16]}"))
    assert result.payment.state == "EXPIRED"  # Tx2 reported the current state
    row = observer.execute(
        "SELECT state, gateway_order_id FROM payments_payment WHERE target_id = %s", [target]
    ).fetchone()
    assert row == ("EXPIRED", None)
    all_clean()


# --- Race 9: a webhook against close_open, both orders (C-8) ---------------------------------------------------


def _close(target_id: int):
    """A real closure of the target (CANCELLED). Deliberate change (owner decision 16): a deadline close now
    refuses a payment with an in-time notice waiting (`test_on_time_notice_races.py`)."""

    def run():
        from django.db import transaction

        with transaction.atomic():
            lock = registry.get(stub.TARGET_TYPE).acquire(
                target_id=target_id, purpose=Purpose.CLOSE, actor_id=None, skip_locked=False
            )
            return len(
                api.close_open(
                    lock=lock,
                    to_state="CANCELLED",
                    reason="TARGET_CLOSED",
                    actor_id=None,
                    correlation_id=uuid.uuid4(),
                    skip_locked=False,
                ).closed
            )

    return run


@pytest.mark.srs("FR-PAY-11", "FR-PAY-7", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize("close_first", [True, False])
def test_race_9_a_capture_and_close_open_give_one_terminal_outcome_and_one_callback(
    monkeypatch, observer, close_first
):
    payer = new_payer()
    target = new_target(payer)
    payment = start(payer, target)
    body = capture_body(payment)
    pause = Pause()
    original = locking.lock_payment

    def paused(payment_id, *, skip_locked):
        row = original(payment_id, skip_locked=skip_locked)
        pause.stop()
        return row

    monkeypatch.setattr(locking, "lock_payment", paused)
    first, second = (_close(target), deliver(body)) if close_first else (deliver(body), _close(target))
    results = _run(
        pause, first, second, second_waits=lambda: blocked_by(observer, pause.pid), what="lock_payment"
    )
    monkeypatch.setattr(locking, "lock_payment", original)
    assert (results["first"][0], results["second"][0]) == ("ok", "ok")
    if close_first:  # the close won: the capture arrived at a CANCELLED payment
        assert state_of(observer, payment) == "CANCELLED" and outcomes(observer, payment) == ["LATE_CAPTURE"]
        assert callbacks(observer, payment, "success") == 0
    else:  # the capture won: close_open found nothing open
        assert state_of(observer, payment) == "SUCCESS" and outcomes(observer, payment) == ["APPLIED"]
        assert callbacks(observer, payment, "success") == 1
    all_clean()


# --- Race 10: lock order, no deadlock ------------------------------------------------------------------------


@pytest.mark.srs("FR-PAY-7", "infrastructure", scope="infrastructure")
def test_race_10_webhooks_on_targets_a_and_b_against_close_open_on_b_and_a_complete_without_a_deadlock(
    monkeypatch,
):
    """Mutation (expected, not yet run): a core that locks the payment before `acquire()` shows a 40P01 here
    (the deadlock count is above zero), so this test fails."""
    payer = new_payer()
    targets = [new_target(payer) for _ in range(4)]
    payments = [start(payer, t) for t in targets]
    deadlocks: list[str] = []

    def count(fn):
        def run():
            try:
                return fn()
            except OperationalError as exc:
                if sqlstate_of(exc) == "40P01":
                    deadlocks.append("40P01")
                raise

        return run

    def webhooks():
        return [deliver(capture_body(p, payment_id=f"pay_{p.pk}"))() for p in payments]

    def closes():
        return [_close(t)() for t in reversed(targets)]

    results = run_many(count(webhooks), count(closes))
    assert deadlocks == [] and all(r[0] == "ok" for r in results.values())
    all_clean()


# --- Race 12: the lock timeout (TD-22, review M-4) ------------------------------------------------------------


@pytest.mark.srs("FR-PAY-7", "infrastructure", scope="infrastructure")
def test_race_12_a_webhook_behind_a_held_target_answers_503_and_the_receipt_waits_for_the_reprocessing_job(
    monkeypatch, observer
):
    payer = new_payer()
    target = new_target(payer)
    payment = start(payer, target)
    body = capture_body(payment)
    monkeypatch.setattr(processing, "LOCK_TIMEOUT_SECONDS", 0.3)
    pause = Pause()
    held = registry.get(stub.TARGET_TYPE)
    original = held.acquire

    def acquire_and_hold(**kwargs):
        lock = original(**kwargs)
        if kwargs["purpose"] is Purpose.CLOSE:
            pause.stop()
        return lock

    monkeypatch.setattr(held, "acquire", acquire_and_hold)
    statuses: dict = {}

    def through_http():
        statuses["code"] = (
            Client()
            .generic(
                "POST",
                "/api/webhooks/payment",
                body,
                "application/json",
                headers=sim.signed_headers(body, timestamp=int(clock.now().timestamp())),
            )
            .status_code
        )
        return statuses["code"]

    results = _run(pause, _close(target), through_http, second_waits=None, what="acquire(CLOSE)")
    assert results["second"][1] == 503  # 55P03 after 0.3 s, answered with Retry-After
    assert outcomes(observer, payment) == ["RECEIVED"]
    monkeypatch.setattr(held, "acquire", original)
    monkeypatch.setattr(jobs, "REPROCESS_AFTER", __import__("datetime").timedelta(0))
    # the close committed (CANCELLED); the reprocessing job now decides the waiting receipt: a late capture
    report = committed(jobs.reprocess_received)
    assert (report.errors, report.done) == (0, 1), report
    assert state_of(observer, payment) == "CANCELLED" and outcomes(observer, payment) == ["LATE_CAPTURE"]
    all_clean()
