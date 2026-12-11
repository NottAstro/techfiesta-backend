# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text)
"""Top-ups under concurrency, on real worker connections that commit (4.11a plan section 13.1; adoption section 2,
C-8; TD-22). Run as its own session: `pytest tests_committed`.

Every race uses NEW participants (payment and ledger rows can never be deleted) and builds its own fixtures: this
suite does not load `tests/topups/conftest.py`. The registration of the payable, the source type and the template
lives in `TopupsConfig.ready()`, so the real handler is in place here. Each race pauses worker `first` while it
holds a lock and checks that `second` is blocked by it (or, for the skip-locked job, finishes on its own), then
releases it and checks one serial outcome and that nothing deadlocked.

IMPLEMENTED (4.11a1a): R1 (the same capture three times), R2 (webhook against the expiry job, both orders),
R4 (two initiations over the cap), R5 (one Idempotency-Key twice). R3, R6, R7 and R8 are 4.11a1b's.

MUTATIONS. Each mutation named below is EXPECTED to fail the race as described: none was run when this file was
written, and the slice record says which were run."""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from datetime import timedelta

import pytest
from django.db import connections
from django.utils import timezone

from apps.accounts.models import Account
from apps.core.errors import ApiError
from apps.festival.models import PlatformSettings
from apps.payments import clock, jobs, webhook
from apps.payments import initiation as payment_initiation
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from apps.topups import crediting, expiry, initiation, locking, verify
from apps.topups.models import TopUp
from tests.ledger.helpers import make_participant
from tests_committed.race import Pause, _run, blocked_by, committed

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-TOP-9", "FR-TOP-10", scope="infrastructure")]


@pytest.fixture(autouse=True)
def _world():
    """A clean fake gateway, an open rate and no limit; settings are committed, not test-transaction values."""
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


# --- helpers ---------------------------------------------------------------------------------------------------


def new_payer() -> int:
    return committed(lambda: make_participant().pk)


def request_for(amount_paise: int = 10000) -> initiation.Request:
    shown = PlatformSettings.objects.values_list("coin_expiry_at", flat=True).get(
        pk=1
    )  # as the terms show it
    return initiation.parse_request(
        {
            "amount_paise": amount_paise,
            "expected_coins": amount_paise // 100 * 10,
            "terms_version": 1,
            "terms_accepted": True,
            "coin_expiry_at": None if shown is None else timezone.localtime(shown).isoformat(),
        }
    )


def begin(payer_id: int, amount_paise: int = 10000, key: str | None = None):
    """A callable starting a top-up through the service on this thread's connection."""
    return lambda: initiation.initiate(
        payer_id=payer_id,
        request=request_for(amount_paise),
        idempotency_key=key or f"key-{uuid.uuid4().hex[:16]}",
        correlation_id=uuid.uuid4(),
    )


def new_topup(payer_id: int, *, window_seconds: float | None = None) -> str:
    """A committed top-up. With `window_seconds` the coin expiry is set that far ahead for the initiation only,
    so the top-up's window (clamped by it, B-3) is that short; the setting is cleared again at once."""
    if window_seconds is not None:
        committed(
            lambda: PlatformSettings.objects.filter(pk=1).update(
                coin_expiry_at=timezone.now() + timedelta(seconds=window_seconds)
            )
        )
    try:
        outcome = committed(begin(payer_id))
    finally:
        if window_seconds is not None:
            committed(lambda: PlatformSettings.objects.filter(pk=1).update(coin_expiry_at=None))
    return outcome.body["topup"]["id"]


def start_payment(payer_id: int, ref: str) -> Payment:
    def run():
        result = payment_initiation.initiate(
            payer=Account.objects.get(pk=payer_id),
            target_type="TOPUP",
            target_ref=ref,
            key=f"key-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        )
        return result.payment.pk

    return Payment.objects.get(pk=committed(run))


def capture_body(payment: Payment, *, event_id: str | None = None) -> bytes:
    return sim.event_body(
        event="payment.captured",
        order_id=payment.gateway_order_id,
        payment_id=f"pay_{uuid.uuid4().hex[:14]}",
        receipt=payment.ref,
        amount=payment.amount_paise,
        event_id=event_id or f"evt_{uuid.uuid4().hex[:12]}",
    )


def deliver(body: bytes):
    return lambda: (
        webhook.receive(
            body=body,
            headers=sim.signed_headers(body, timestamp=int(clock.now().timestamp())),
            address="203.0.113.7",
        ).status
    )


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


def one(observer, sql: str, params=()):
    return observer.execute(sql, list(params)).fetchone()[0]


def credits_of(observer, payer_id: int) -> int:
    return one(
        observer,
        "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = %s",
        [payer_id, crediting.CREDIT],
    )


def balance_of(observer, payer_id: int) -> int:
    row = observer.execute(
        "SELECT balance FROM ledger_balance WHERE participant_id = %s", [payer_id]
    ).fetchone()
    return row[0] if row else 0


def all_clean(observer) -> None:
    """`topups_verify` finds nothing, apart from check 4 on entries that are not top-ups' own: other race
    modules post `TOPUP_CREDIT` as a generic credit with a probe source. Top-up-sourced credits are checked
    here directly."""
    found = [line for line in committed(verify.problems) if "top-up credit entry" not in line]
    assert found == []
    assert (
        one(
            observer,
            "SELECT count(*) FROM ledger_ledgerentry e WHERE e.type = %s AND e.source_type = 'topup' AND NOT EXISTS "
            "(SELECT 1 FROM topups_topup t WHERE t.ref = e.source_id AND t.state = 'CREDITED' AND t.credit_entry_id = e.id)",
            [crediting.CREDIT],
        )
        == 0
    )


# --- R1: the same capture, delivered three times at once (AT-TOP-04; FR-TOP-10; C-8) ---------------------------


@pytest.mark.srs("AT-TOP-04", "FR-TOP-10", "FR-PAY-7", "infrastructure", scope="infrastructure")
def test_r1_the_same_capture_three_times_at_once_gives_one_credit_one_email_and_one_audit_row(observer):
    """Mutation (expected, not yet run): with the handler's state re-check removed the core still calls
    `on_success` once (DUPLICATE_CAPTURE is classified first); with both re-checks removed by a direct double
    call, the ledger key replays and `post_credit` raises `TopupInvariant`. Recorded as layers."""
    payer = new_payer()
    ref = new_topup(payer, window_seconds=None)
    payment = start_payment(payer, ref)
    body = capture_body(payment)
    results = run_many(deliver(body), deliver(body), deliver(body))
    assert [r[1] for r in results.values()] == [200, 200, 200]
    assert one(observer, "SELECT state FROM topups_topup WHERE ref = %s", [ref]) == "CREDITED"
    assert credits_of(observer, payer) == 1 and balance_of(observer, payer) == 1000
    assert (
        one(
            observer,
            "SELECT count(*) FROM notifications_emaillog WHERE account_id = %s AND template = 'topup_confirmed'",
            [payer],
        )
        == 1
    )
    assert (
        one(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'topups.credited' AND target_id = %s",
            [ref],
        )
        == 1
    )
    all_clean(observer)


# --- R2: a webhook against the expiry job, both orders (AT-PAY-05; C-5, C-8) ------------------------------------


@pytest.mark.srs("AT-PAY-05", "FR-PAY-11", "FR-TOP-9", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize("job_first", [True, False])
def test_r2_a_late_capture_and_the_topup_expiry_job_end_in_one_state_whichever_holds_the_locks_first(
    monkeypatch, observer, job_first
):
    """Mutation (expected, not yet run): with the job's re-check under the lock removed, the guard trigger
    refuses the second transition and the report's error count is 1."""
    payer = new_payer()
    ref = new_topup(payer, window_seconds=1.5)
    payment = start_payment(payer, ref)
    time.sleep(2.0)  # the top-up's window (and so the payment's deadline) has passed
    body = capture_body(payment)
    pause = Pause()
    original = locking.keep

    def paused(lock, session):
        original(lock, session)  # the locks are held now: G1, G3 and the top-up row
        pause.stop()

    monkeypatch.setattr(locking, "keep", paused)
    report = {}

    def job():
        report["done"] = expiry.expire_due()
        return report["done"]

    first, second = (job, deliver(body)) if job_first else (deliver(body), job)
    results = _run(
        pause,
        first,
        second,
        second_waits=(lambda: blocked_by(observer, pause.pid)) if job_first else None,  # the job never waits
        what="TopupPayable.acquire",
    )
    monkeypatch.setattr(locking, "keep", original)
    assert (results["first"][0], results["second"][0]) == ("ok", "ok")
    reports = [results[name][1] for name in ("first", "second") if hasattr(results[name][1], "errors")]
    assert all(r.errors == 0 for r in reports)
    assert expiry.expire_due().errors == 0  # whatever is left, the job finds nothing to do
    assert jobs.expire_due().errors == 0
    assert (
        one(observer, "SELECT state || '/' || close_reason FROM topups_topup WHERE ref = %s", [ref])
        == "UNFULFILLED/EXPIRED"
    )
    assert one(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "EXPIRED"
    assert [
        row[0]
        for row in observer.execute(
            "SELECT outcome FROM payments_webhookreceipt WHERE payment_id = %s", [payment.pk]
        ).fetchall()
    ] == ["LATE_CAPTURE"]
    assert credits_of(observer, payer) == 0 and balance_of(observer, payer) == 0
    all_clean(observer)


# --- R4: two initiations whose sum exceeds the maximum (AT-TOP-14; TU-6; K-9) ----------------------------------


@pytest.mark.srs("AT-TOP-14", "FR-TOP-6", "infrastructure", scope="infrastructure")
def test_r4_two_initiations_that_each_fit_alone_but_not_together_give_one_201_and_one_409(observer):
    """Mutation (expected, not yet run): moving the allowance read before `ledger.lock()` lets both pass, so
    this test fails (two top-ups)."""
    committed(lambda: PlatformSettings.objects.filter(pk=1).update(topup_max_total_paise=50000))
    payer = new_payer()
    results = run_many(begin(payer, 30000), begin(payer, 30000))
    kinds = sorted(r[0] for r in results.values())
    assert kinds == ["ok", "refused"], results
    refused = next(r for r in results.values() if r[0] == "refused")
    assert refused[1] == 409 and "amount_paise" in refused[2]
    assert one(observer, "SELECT count(*) FROM topups_topup WHERE payer_id = %s", [payer]) == 1
    assert (
        one(
            observer,
            "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = %s",
            [payer, crediting.PENDING],
        )
        == 1
    )
    all_clean(observer)


# --- R5: one Idempotency-Key twice, on two connections (FR-API-6; TU-15) --------------------------------------


@pytest.mark.srs("FR-API-6", "FR-TOP-7", "infrastructure", scope="infrastructure")
def test_r5_the_same_key_twice_gives_one_top_up_one_pending_note_and_one_replay(observer):
    """Mutation (expected, not yet run): with the pre-check removed it converges through `KeyConflict` and the
    restart; with the restart removed too, a 500."""
    payer = new_payer()
    key = f"key-{uuid.uuid4().hex[:16]}"
    results = run_many(begin(payer, 10000, key), begin(payer, 10000, key))
    outcomes = [r[1] for r in results.values()]
    assert all(r[0] == "ok" for r in results.values()), results
    assert sorted(o.replayed for o in outcomes) == [False, True]
    assert outcomes[0].body == outcomes[1].body
    assert one(observer, "SELECT count(*) FROM topups_topup WHERE payer_id = %s", [payer]) == 1
    assert (
        one(
            observer,
            "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = %s",
            [payer, crediting.PENDING],
        )
        == 1
    )
    all_clean(observer)


assert TopUp  # imported for the type of the committed rows these races read
