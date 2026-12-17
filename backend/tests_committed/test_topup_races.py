# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text)
"""Top-ups under concurrency, on real worker connections that commit (4.11a plan section 13.1; adoption section 2,
C-8; TD-22). Run as its own session: `pytest tests_committed`.

Every race uses NEW participants (payment and ledger rows can never be deleted) and builds its own fixtures: this
suite does not load `tests/topups/conftest.py`. The registration of the payable, the source type and the template
lives in `TopupsConfig.ready()`, so the real handler is in place here. Each race pauses worker `first` while it
holds a lock and checks that `second` is blocked by it (or, for the skip-locked job, finishes on its own), then
releases it and checks one serial outcome and that nothing deadlocked.

IMPLEMENTED (4.11a1a): R1 (the same capture three times), R2 (webhook against the expiry job, both orders),
R4 (two initiations over the cap), R5 (one Idempotency-Key twice).
IMPLEMENTED (4.11a1b): R3 (webhook against 4.5's expiry job, both orders), R6 (initiation against an Admin rate
change, both orders), R7 (a top-up credit, a redemption start and a manual credit for one participant, rounds
of three at once), R8 (`apply_missed` against the webhook, both orders).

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
from apps.analytics.reports import circulation
from apps.core.errors import ApiError
from apps.festival import sales_gate
from apps.festival import service as festival_service
from apps.festival.models import PlatformSettings
from apps.ledger import corrections
from apps.ledger import verify as ledger_verify
from apps.ledger.types import EntryType
from apps.payments import clock, jobs, reconcile, webhook
from apps.payments import initiation as payment_initiation
from apps.payments import locking as payment_locking
from apps.payments.adapters import fake
from apps.payments.adapters import fake_simulator as sim
from apps.payments.adapters.base import GatewayUnavailable
from apps.payments.models import Payment
from apps.redemption import verify as redemption_verify
from apps.redemption.services import flow
from apps.topups import crediting, expiry, initiation, locking, selectors, verify
from apps.topups.models import TopUp
from tests.ledger.helpers import credit, make_participant
from tests.redemption.world import make_scene, new_key
from tests_committed.race import Pause, _run, active_admin, blocked_by, committed, pause_race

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
            topup_closed=False,
            topup_stock_guard_margin_coins=None,
        )
    )
    yield
    committed(
        lambda: PlatformSettings.objects.filter(pk=1).update(
            topup_closed=False, topup_stock_guard_margin_coins=None
        )
    )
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


def capture_body(payment: Payment, *, event_id: str | None = None, payment_id: str | None = None) -> bytes:
    return sim.event_body(
        event="payment.captured",
        order_id=payment.gateway_order_id,
        payment_id=payment_id or f"pay_{uuid.uuid4().hex[:14]}",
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


# --- R3: a webhook against 4.5's own expiry job, on a payment past its deadline (AT-PAY-05; C-5, C-8) ----------


@pytest.mark.srs("AT-PAY-05", "FR-PAY-11", "FR-TOP-9", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize("job_first", [True, False])
def test_r3_a_late_capture_and_the_payments_expiry_job_end_in_the_same_state_as_r2_whichever_is_first(
    monkeypatch, observer, job_first
):
    """Same end state as R2's job-first case. Mutation (expected, not yet run): the job's re-check under the
    payment lock removed, so the guard trigger refuses the second transition (`report.errors == 1`)."""
    payer = new_payer()
    ref = new_topup(payer, window_seconds=1.5)
    payment = start_payment(payer, ref)
    time.sleep(2.0)  # the top-up's window (and so the payment's deadline) has passed
    body = capture_body(payment)
    pause = Pause()
    original = payment_locking.lock_payment

    def paused(payment_id, *, skip_locked):
        row = original(payment_id, skip_locked=skip_locked)
        pause.stop()  # the payment row is locked now
        return row

    monkeypatch.setattr(payment_locking, "lock_payment", paused)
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
    monkeypatch.setattr(payment_locking, "lock_payment", original)
    assert (results["first"][0], results["second"][0]) == ("ok", "ok")
    reports = [results[name][1] for name in ("first", "second") if hasattr(results[name][1], "errors")]
    assert all(r.errors == 0 for r in reports)
    assert jobs.expire_due().errors == 0 and expiry.expire_due().errors == 0  # nothing left to do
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


# --- R6: an initiation against an Admin's rate change (FR-TOP-4; TU-4; AT-TOP-05) ------------------------------


def change_rate(rate: int):
    """A callable changing the rate through the real settings service, as an Admin; returns the new version."""
    admin = active_admin()

    def run():
        current = PlatformSettings.objects.get(pk=1)
        return festival_service.update_settings(
            {"topup_coins_per_rupee": rate},
            expected_version=current.version,
            actor=Account.objects.get(pk=admin),
            reason="Race",
            correlation_id=uuid.uuid4(),
        ).version

    return run


def recorded_rate_10() -> None:
    """Leave rate 10 recorded in a settings version's history (the fixture sets it without a version, so a
    change to the same value would be refused as no change): through 11 and back."""
    committed(change_rate(11))
    committed(change_rate(10))


def stored_rate_matches_its_settings_version(observer, ref: str) -> tuple[int, int, int]:
    """(stored rate, coins, the rate its settings version recorded): the stamp is read once, never mixed."""
    rate, coins, recorded = observer.execute(
        "SELECT t.rate_coins_per_rupee, t.coins, (h.after ->> 'topup_coins_per_rupee')::int "
        "FROM topups_topup t JOIN festival_platformsettingshistory h ON h.version = t.settings_version "
        "WHERE t.ref = %s",
        [ref],
    ).fetchone()
    return rate, coins, recorded


@pytest.mark.srs("FR-TOP-4", "AT-TOP-05", "FR-TOP-10", "infrastructure", scope="infrastructure")
def test_r6_an_initiation_that_read_the_old_rate_stores_it_whole_and_a_late_one_is_refused_409(
    monkeypatch, observer
):
    """The initiation reads one settings stamp; the Admin's change is not blocked by it (no lock on the
    settings row) and commits while the initiation is paused after the read. The top-up keeps the OLD rate, with
    the settings version it read (never a mix of the two), and the next initiation, still carrying the old
    `expected_coins`, is a 409. Mutation (expected, not yet run): `_insert` re-reading the rate instead of using
    the stamp stores a rate that disagrees with `settings_version` (or `coins`)."""
    recorded_rate_10()
    before = one(observer, "SELECT version FROM festival_platformsettings WHERE id = 1")
    payer = new_payer()
    pause = Pause()
    original = selectors.settings_stamp

    def paused():
        stamp = original()
        pause.stop()  # the stamp is read; the payer's ledger locks are held
        return stamp

    monkeypatch.setattr(selectors, "settings_stamp", paused)
    results = _run(
        pause, begin(payer, 10000), change_rate(20), second_waits=None, what="selectors.settings_stamp"
    )
    monkeypatch.setattr(selectors, "settings_stamp", original)
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    ref = results["first"][1].body["topup"]["id"]
    assert results["second"][1] > before  # the Admin's change committed while the initiation was paused
    assert stored_rate_matches_its_settings_version(observer, ref) == (10, 1000, 10)
    assert one(observer, "SELECT settings_version FROM topups_topup WHERE ref = %s", [ref]) == before
    refused = run_many(begin(payer, 10000))  # the old expected_coins (1000) against the new rate (20)
    assert refused[0][0] == "refused" and refused[0][1] == 409 and "expected_coins" in refused[0][2], refused
    assert one(observer, "SELECT count(*) FROM topups_topup WHERE payer_id = %s", [payer]) == 1
    all_clean(observer)


@pytest.mark.srs("FR-TOP-4", "AT-TOP-05", "FR-TOP-10", "infrastructure", scope="infrastructure")
def test_r6_a_change_committed_first_gives_the_new_rate_whole_to_a_request_that_expects_it(observer):
    recorded_rate_10()
    payer = new_payer()
    new_version = committed(change_rate(20))
    shown = initiation.parse_request(
        {
            "amount_paise": 10000,
            "expected_coins": 2000,
            "terms_version": 1,
            "terms_accepted": True,
            "coin_expiry_at": None,
        }
    )
    outcome = committed(
        lambda: initiation.initiate(
            payer_id=payer,
            request=shown,
            idempotency_key=f"key-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        )
    )
    ref = outcome.body["topup"]["id"]
    assert stored_rate_matches_its_settings_version(observer, ref) == (20, 2000, 20)
    assert one(observer, "SELECT settings_version FROM topups_topup WHERE ref = %s", [ref]) == new_version
    old = run_many(begin(payer, 10000))  # expecting 1000 coins: a mismatch, never a mixed rate
    assert old[0][0] == "refused" and old[0][1] == 409 and "expected_coins" in old[0][2], old
    all_clean(observer)


# --- R7: a top-up credit, a redemption start and a manual credit for one participant (adoption C-2) ----------


@pytest.mark.srs("FR-TOP-9", "FR-LDG-9", "FR-LDG-16", "infrastructure", scope="infrastructure")
def test_r7_a_top_up_credit_a_redemption_start_and_a_manual_credit_at_once_never_deadlock(observer):
    """Three workers released together on one participant, over several rounds: the top-up's `acquire` takes
    the ledger locks (G1 then G3) before the top-up row, as the redemption start and the manual credit take
    them, so there is no cycle. Both verifiers stay clean. Mutation (expected, attributed to contract test
    C-2): `acquire` locking the top-up row before `ledger.lock()` gives `LedgerMisuse` here, or a 40P01 in the
    worker (an `error` result, which `run_many` raises)."""
    admin = active_admin()
    for _round in range(4):
        scene = committed(lambda: make_scene(price=70, stock=5, funds=500))
        payer = scene.participant.pk
        unique_id = scene.participant.unique_user_id
        ref = new_topup(payer)
        payment = start_payment(payer, ref)

        def start_redemption(scene=scene, payer=payer):
            return flow.start(
                participant=Account.objects.get(pk=payer),
                token=scene.payload,
                item_ref=scene.item.ref,
                request_key=new_key(),
                correlation_id=uuid.uuid4(),
            ).ref

        def manual_credit(unique_id=unique_id):
            return corrections.request_adjustment(
                actor_id=admin,
                unique_user_id=unique_id,
                kind="MANUAL_CREDIT",
                amount=60,
                reason="Race",
                direction=None,
                linked_transaction_id=None,
                request_key=f"key-{uuid.uuid4().hex[:16]}",
                correlation_id=uuid.uuid4(),
            ).status

        results = run_many(deliver(capture_body(payment)), start_redemption, manual_credit)
        assert results[0] == ("ok", 200) and results[1][0] == "ok" and results[2][0] == "ok", results
        assert one(observer, "SELECT state FROM topups_topup WHERE ref = %s", [ref]) == "CREDITED"
        assert (
            one(
                observer,
                "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND source_type = 'topup'"
                " AND type = %s",
                [payer, crediting.CREDIT],
            )
            == 1
        )
        assert (
            one(
                observer,
                "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = 'MANUAL_CREDIT'",
                [payer],
            )
            == 1
        )
        all_clean(observer)
        assert committed(ledger_verify.problems) == []
        assert committed(redemption_verify.problems) == []


# --- R8: an Admin's apply_missed against the webhook on one top-up (OQ-P1; FR-PAY-7) -----------------------------


@pytest.mark.srs("FR-PAY-7", "FR-TOP-9", "FR-TOP-10", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize("webhook_first", [True, False])
def test_r8_apply_missed_and_the_webhook_for_one_top_up_give_one_credit_and_the_loser_is_a_duplicate(
    monkeypatch, observer, webhook_first
):
    """The first worker pauses holding the top-up's locks (G1, G3, the top-up row); the second is seen blocked
    behind them. Mutation (expected, not yet run): `apply_missed` crediting directly would credit twice (the
    AST guard of `crediting.py` fails first)."""
    payer = new_payer()
    ref = new_topup(payer)
    payment = start_payment(payer, ref)
    admin = active_admin()
    both = f"pay_{uuid.uuid4().hex[:14]}"
    captured = sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id=both)
    assert captured.gateway_payment_id == both
    body = capture_body(payment, payment_id=both)
    pause = Pause()
    original = locking.keep

    def paused(lock, session):
        original(lock, session)
        pause.stop()

    monkeypatch.setattr(locking, "keep", paused)

    def apply():
        return reconcile.apply_missed(
            payment_ref=payment.ref, actor_id=admin, correlation_id=uuid.uuid4(), reason="Race"
        ).outcome

    first, second = (deliver(body), apply) if webhook_first else (apply, deliver(body))
    results = _run(
        pause,
        first,
        second,
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="TopupPayable.acquire",
    )
    monkeypatch.setattr(locking, "keep", original)
    assert (results["first"][0], results["second"][0]) == ("ok", "ok"), results
    winner, loser = (results["first"][1], results["second"][1])
    if webhook_first:
        assert winner == 200 and loser == "DUPLICATE", results
    else:
        assert winner == "APPLIED" and loser == 200, results
    assert one(observer, "SELECT state FROM topups_topup WHERE ref = %s", [ref]) == "CREDITED"
    assert one(observer, "SELECT state FROM payments_payment WHERE id = %s", [payment.pk]) == "SUCCESS"
    assert credits_of(observer, payer) == 1 and balance_of(observer, payer) == 1000
    assert (
        one(
            observer,
            "SELECT count(*) FROM notifications_emaillog WHERE account_id = %s AND template = 'topup_confirmed'",
            [payer],
        )
        == 1
    )
    outcomes = sorted(
        row[0]
        for row in observer.execute(
            "SELECT outcome FROM payments_webhookreceipt WHERE payment_id = %s", [payment.pk]
        ).fetchall()
    )
    assert outcomes == ["APPLIED", "DUPLICATE"], outcomes
    all_clean(observer)


assert TopUp  # imported for the type of the committed rows these races read


# --- R9: the manual close against order creation (4.11b2; FR-TOP-6c) ----------------------------------------


def close_topups():
    """A callable closing top-ups through the real settings service, as an Admin; returns the new version."""
    admin = active_admin()

    def run():
        current = PlatformSettings.objects.get(pk=1)
        return festival_service.update_settings(
            {"topup_closed": True},
            expected_version=current.version,
            actor=Account.objects.get(pk=admin),
            reason="Race",
            correlation_id=uuid.uuid4(),
        ).version

    return run


def topups_of(observer, payer_id: int) -> int:
    return one(observer, "SELECT count(*) FROM topups_topup WHERE payer_id = %s", [payer_id])


@pytest.mark.srs("FR-TOP-6c", "infrastructure", scope="infrastructure")
def test_r9_a_close_waits_for_a_sale_in_flight_and_no_sale_starts_after_it(monkeypatch, observer):
    """The initiation has read "open" and is paused: the close must wait for it, so the top-up exists before
    the close commits. Mutation: without `hold_for_sale` in `_initiate` the close commits during the pause."""
    close = close_topups()
    payer = new_payer()
    results = pause_race(monkeypatch, observer, begin(payer), close, owner=selectors, name="settings_stamp")
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    later = run_many(begin(payer))
    assert later[0][:2] == ("refused", 409), later
    assert topups_of(observer, payer) == 1
    all_clean(observer)


@pytest.mark.srs("FR-TOP-6c", "infrastructure", scope="infrastructure")
def test_r9_a_sale_that_arrives_during_a_close_waits_and_is_refused(monkeypatch, observer):
    """The close holds the gate and is not yet committed: the initiation must wait, then read "closed".
    Mutation: without `hold_for_change` the initiation reads the old "open" row and creates an order."""
    close = close_topups()
    payer = new_payer()
    results = pause_race(monkeypatch, observer, close, begin(payer), owner=sales_gate, name="hold_for_change")
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409), results
    assert topups_of(observer, payer) == 0
    all_clean(observer)


@pytest.mark.srs("FR-TOP-6c", "infrastructure", scope="infrastructure")
def test_r9_a_payment_that_arrives_during_a_close_waits_and_no_gateway_order_is_made(monkeypatch, observer):
    payer = new_payer()
    ref = new_topup(payer)
    close = close_topups()

    def pay():
        return payment_initiation.initiate(
            payer=Account.objects.get(pk=payer),
            target_type="TOPUP",
            target_ref=ref,
            key=f"key-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        ).payment.pk

    results = pause_race(monkeypatch, observer, close, pay, owner=sales_gate, name="hold_for_change")
    assert results["first"][0] == "ok" and results["second"][0] == "refused", results
    assert one(observer, "SELECT count(*) FROM payments_payment WHERE payer_id = %s", [payer]) == 0
    all_clean(observer)


@pytest.mark.srs("FR-TOP-6c", "infrastructure", scope="infrastructure")
def test_r9_a_retry_that_arrives_during_a_close_waits_and_makes_no_gateway_order(monkeypatch, observer):
    """The resume of a payment left without an order (MEDIUM-1). Mutation: without `recheck_new_order`, or
    without `hold_for_change`, the retry creates the order."""
    payer = new_payer()
    ref = new_topup(payer)
    key = f"key-{uuid.uuid4().hex[:16]}"

    def pay():
        return payment_initiation.initiate(
            payer=Account.objects.get(pk=payer),
            target_type="TOPUP",
            target_ref=ref,
            key=key,
            correlation_id=uuid.uuid4(),
        ).payment.pk

    monkeypatch.setitem(fake.FAILURES, "create_order", 1)
    with pytest.raises(GatewayUnavailable):
        committed(pay)
    close = close_topups()
    results = pause_race(monkeypatch, observer, close, pay, owner=sales_gate, name="hold_for_change")
    assert results["first"][0] == "ok" and results["second"][0] == "refused", results
    row = one(
        observer,
        "SELECT state || ':' || coalesce(gateway_order_id, '-') FROM payments_payment WHERE payer_id = %s",
        [payer],
    )
    assert row == "CANCELLED:-", row
    all_clean(observer)


# --- R10: the stock guard is approximate under concurrency (4.11b2; FR-TOP-6b) ------------------------------
#
# What is guaranteed: a top-up is judged against the figures committed when it asks (in one statement), and it
# never waits on anyone for them. What is NOT: the coins a top-up will buy are not in the figures until it is
# credited, so any number of top-ups admitted before the threshold is crossed are all honoured.


def guard_with_headroom(coins: int) -> None:
    """Set the margin so that `coins` more spendable coins trip it. Other races leave balances behind, so the
    margin is relative to the figures as they are."""

    def run():
        spendable, stock_value = circulation.stock_guard_figures()
        excess = spendable - stock_value
        if excess < 0:
            credit(make_participant(), -excess, EntryType.REGISTRATION_REWARD)
            excess = 0
        PlatformSettings.objects.filter(pk=1).update(topup_stock_guard_margin_coins=excess + coins)

    committed(run)


@pytest.mark.srs("FR-TOP-6b", "AT-TOP-16", "infrastructure", scope="infrastructure")
def test_r10_a_sale_does_not_wait_for_an_uncommitted_credit_and_is_refused_once_it_commits(
    monkeypatch, observer
):
    """No global lock: while the credit that crosses the margin is uncommitted, another participant's top-up
    reads the old figures and starts. After the commit, the next one is refused, and the one already started
    is still paid and credited."""
    first_payer, second_payer, third_payer = new_payer(), new_payer(), new_payer()
    payment = start_payment(first_payer, new_topup(first_payer))
    guard_with_headroom(500)
    second_key = f"key-{uuid.uuid4().hex[:16]}"
    results = pause_race(
        monkeypatch,
        observer,
        deliver(capture_body(payment)),  # credits 1,000 coins: past the margin
        begin(second_payer, key=second_key),
        owner=crediting,
        name="post_credit",
        second_blocks=False,
    )
    monkeypatch.undo()
    sim.reset()
    assert results["first"] == ("ok", 200) and results["second"][0] == "ok", results
    assert run_many(begin(third_payer))[0][:2] == ("refused", 409)

    ref = results["second"][1].body["topup"]["id"]
    assert committed(deliver(capture_body(start_payment(second_payer, ref)))) == 200
    assert balance_of(observer, second_payer) == 1000
    all_clean(observer)


@pytest.mark.srs("FR-TOP-6b", "infrastructure", scope="infrastructure")
def test_r10_top_ups_admitted_together_may_take_the_circulation_past_the_margin(observer):
    """The documented limit: each buys 1,000 coins with 500 of headroom, and both are admitted and credited."""
    payers = [new_payer(), new_payer()]
    guard_with_headroom(500)
    results = run_many(begin(payers[0]), begin(payers[1]))
    assert [results[i][0] for i in (0, 1)] == ["ok", "ok"], results
    for index, payer in enumerate(payers):
        ref = results[index][1].body["topup"]["id"]
        assert committed(deliver(capture_body(start_payment(payer, ref)))) == 200
        assert balance_of(observer, payer) == 1000
    assert run_many(begin(new_payer()))[0][:2] == ("refused", 409)
    all_clean(observer)
