# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""Redemption under concurrency, on real worker connections that commit (4.12a plan section 13.1; races R1 to
R4 and R7). Run as its own session: `pytest tests_committed`.

Each race uses NEW participants, stalls and items (movements and ledger rows can never be deleted) and reads
state through the `observer` connection. Two workers run the real service code; worker `first` is paused
while it holds its locks, the observer checks that `second` is blocked by it (or, for the job, finishes on its
own), then `first` is released and one serial outcome is checked, with `redemption_verify` and the ledger
verifier clean. Builders come from `tests/redemption/world.py` (a plain module: this suite loads no app
conftest, and `RedemptionConfig.ready()` registers the source and the releaser).

MUTATIONS. The mutated runs named below were NOT run when this file was written; each docstring says
"expected". The slice record states which were run and with what result."""

from __future__ import annotations

import random
import threading
import uuid
from datetime import timedelta

import pytest
from django.db import connections
from django.db.backends.signals import connection_created
from django.utils import timezone

from apps.accounts.models import Account
from apps.accounts.services import staff_accounts
from apps.core.errors import ApiError
from apps.festival.models import PlatformSettings
from apps.ledger import clock, tasks
from apps.ledger import locks as ledger_locks
from apps.ledger import verify as ledger_verify
from apps.redemption import locks as stock_locks
from apps.redemption import verify
from apps.redemption.models import Redemption
from apps.redemption.services import flow, inventory, stalls
from tests.ledger.helpers import credit, make_participant
from tests.redemption.world import Scene, make_scene, new_key
from tests_committed.race import committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-RDM-21", "FR-RDM-16", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _lock_timeout():
    """No test can hang on a lock: every connection opened meanwhile gives up after 25 s."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


# --- Setup and helpers -------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _settings_restored(observer):
    yield
    observer.execute(
        "UPDATE festival_platformsettings SET redemption_starts_per_participant = 20 WHERE id = 1"
    )


@pytest.fixture
def production_timeouts():
    """R11: the TD-22 values, applied to every connection a worker opens."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '15s'")
            cursor.execute("SET statement_timeout = '30s'")
            cursor.execute("SET idle_in_transaction_session_timeout = '180s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


def run_pair(first, second) -> dict:
    """Two workers released together by a barrier; their results, or their errors, by name."""
    out: dict = {}
    start = threading.Barrier(2, timeout=10)

    def worker(name, fn):
        try:
            start.wait()
            out[name] = ("ok", fn())
        except BaseException as exc:  # noqa: BLE001  (reported to the test)
            out[name] = ("error", repr(exc))
        finally:
            connections.close_all()

    threads = [
        threading.Thread(target=worker, args=(name, fn), name=name)
        for name, fn in (("first", first), ("second", second))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not any(thread.is_alive() for thread in threads), out
    return out


def new_scene(**kwargs) -> Scene:
    return committed(lambda: make_scene(**kwargs))


def funded(amount: int = 500) -> int:
    def make():
        participant = make_participant()
        credit(participant, amount)
        return participant.pk

    return committed(make)


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def clean() -> None:
    assert committed(verify.problems) == []
    assert committed(ledger_verify.problems) == []


def start_as(participant_pk: int, scene: Scene, *, item_ref: str | None = None):
    def run():
        return flow.start(
            participant=Account.objects.get(pk=participant_pk),
            token=scene.payload,
            item_ref=item_ref or scene.item.ref,
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        ).ref

    return run


def confirm_as(scene: Scene, ref: str, *, key: str | None = None, code: str | None = None):
    def run():
        outcome = flow.confirm(
            stall_account=Account.objects.get(pk=scene.vendor.account_id),
            ref=ref,
            code=code,
            request_key=key or new_key(),
            correlation_id=uuid.uuid4(),
        )
        return (outcome.ref, outcome.replayed)

    return run


def started(scene: Scene, participant_pk: int | None = None) -> tuple[str, int]:
    pk = participant_pk or scene.participant.pk
    return committed(start_as(pk, scene)), pk


def started_in_the_past(monkeypatch, scene: Scene, minutes: int = 90) -> str:
    past = timezone.now() - timedelta(minutes=minutes)
    with monkeypatch.context() as patched:
        patched.setattr(clock, "posting_instant", lambda: past)
        return committed(start_as(scene.participant.pk, scene))


def count(observer, table: str, where: str, *params) -> int:
    """A scoped count: earlier races leave rows behind (ledger and movement rows are never deleted)."""
    return scalar(observer, f"SELECT count(*) FROM {table} WHERE {where}", list(params))


def entries(observer, scene: Scene, entry_type: str) -> int:
    return count(
        observer, "ledger_ledgerentry", "type = %s AND participant_id = %s", entry_type, scene.participant.pk
    )


def movements(observer, scene: Scene, kind: str) -> int:
    return count(observer, "redemption_stockmovement", "kind = %s AND item_id = %s", kind, scene.item.pk)


def counters(observer, item_pk: int) -> tuple:
    return observer.execute(
        "SELECT stock_total, stock_remaining, reserved, dispensed "
        "FROM redemption_inventoryitem WHERE id = %s",
        [item_pk],
    ).fetchone()


# --- R1, R2: the last unit, and one balance (AT-RDM-09, AT-PAY-10) -----------------------------------------


@pytest.mark.srs("AT-RDM-09", "FR-RDM-21", "FR-DATA-13", scope="infrastructure")
def test_r1_two_participants_one_unit_exactly_one_start_wins(monkeypatch, observer):
    """Mutation (run at CP-3 in a scratch run and CAUGHT; see the slice record): reading the item without its
    lock lets both pass the check, and the
    CHECK `redemption_item_stock_identity` refuses the second as an IntegrityError (a 500), so this test
    fails; an oversell is still impossible."""
    scene = new_scene(stock=1)
    other = funded()
    results = pause_race(
        monkeypatch,
        observer,
        start_as(scene.participant.pk, scene),
        start_as(other, scene),
        owner=stock_locks,
        name="after_stock_locked",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:3] == ("refused", 409, "OUT_OF_STOCK")
    assert counters(observer, scene.item.pk) == (1, 0, 1, 0)
    assert movements(observer, scene, "RESERVE") == 1
    clean()


@pytest.mark.srs("AT-PAY-10", "FR-LDG-9", scope="infrastructure")
def test_r2_one_participant_two_items_enough_coins_for_one(monkeypatch, observer):
    """No mutation in 4.12 code: the guard is the engine's G3 lock (4.4a race 1). The loser leaves no reserved
    stock."""
    scene = new_scene(price=70, funds=100)
    second = new_scene(price=70, funds=0)
    results = pause_race(
        monkeypatch,
        observer,
        start_as(scene.participant.pk, scene),
        start_as(scene.participant.pk, second),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    # `second` names a stall and an item of another scene; its token belongs to that stall.
    assert results["first"][0] == "ok"
    assert results["second"][:3] == ("refused", 409, "INSUFFICIENT_COINS")
    assert counters(observer, second.item.pk) == (10, 10, 0, 0)
    assert counters(observer, scene.item.pk) == (10, 9, 1, 0)
    clean()


# --- R3: confirmation against expiry, both orders ----------------------------------------------------------


@pytest.mark.srs("AT-RDM-06", "FR-RDM-14", "FR-LDG-19", scope="infrastructure")
def test_r3_the_job_first_then_the_confirmation_is_refused_and_stock_returns_once(monkeypatch, observer):
    """Mutation (run in a scratch run at CP-3; see the slice record): without the state re-check, the engine
    still refuses the settlement of a RELEASED hold with HOLD_NOT_ACTIVE, which maps to the same 409, so this
    race is two-layered and the test does not fail: the layer removed is 4.12's, the engine's holds. The
    cancel path differs: `release()` replays an existing RETURN before it checks the state (engine.py
    823-825), which is why `_no_replay` raises on any replayed resolution (adoption M-2)."""
    scene = new_scene()
    ref = started_in_the_past(monkeypatch, scene)
    results = pause_race(
        monkeypatch,
        observer,
        tasks.release_expired_holds,
        confirm_as(scene, ref),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["first"][1] == 1
    assert results["second"][:3] == ("refused", 409, "VALIDATION_FAILED")
    assert "code" in results["second_errors"]
    assert scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [ref]) == "EXPIRED"
    assert counters(observer, scene.item.pk) == (10, 10, 0, 0)
    assert entries(observer, scene, "REDEMPTION_DEBIT") == 0
    assert movements(observer, scene, "RETURN") == 1
    clean()


@pytest.mark.srs("AT-RDM-06", "FR-RDM-14", scope="infrastructure")
def test_r3_the_confirmation_first_then_the_job_skips_and_finds_it_settled(monkeypatch, observer):
    """Mutation (expected, not yet run): a releaser without `SKIP LOCKED` on the participant's rows would wait
    for the confirmation, so the second operation would not finish while the first is paused and this test
    fails on its timing assertion (R8 is folded in here)."""
    scene = new_scene()
    ref = started_in_the_past(monkeypatch, scene)
    code = scalar(observer, "SELECT code FROM redemption_redemption WHERE ref = %s", [ref])
    expires = scalar(observer, "SELECT expires_at FROM ledger_hold WHERE source_id = %s", [ref])
    # The confirmation judges expiry at a moment just before `expires_at`; the job's own check uses the same
    # patched clock, so the interesting part is that it skips at once instead of waiting.
    monkeypatch.setattr(clock, "posting_instant", lambda: expires - timedelta(minutes=1))
    results = pause_race(
        monkeypatch,
        observer,
        confirm_as(scene, ref, code=code),
        tasks.release_expired_holds,
        owner=ledger_locks,
        name="after_balances_locked",
        second_blocks=False,
    )
    assert results["first"][0] == "ok" and results["second"][1] == 0
    assert scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [ref]) == "CONFIRMED"
    assert committed(tasks.release_expired_holds) == 0
    assert counters(observer, scene.item.pk) == (10, 9, 0, 1)
    assert entries(observer, scene, "REDEMPTION_DEBIT") == 1
    clean()


# --- R8: the job while a start holds the item row ---------------------------------------------------------


@pytest.mark.srs("AT-RDM-06", "FR-RDM-14", scope="infrastructure")
def test_r8_the_job_skips_a_hot_item_at_once_and_releases_on_the_next_run(monkeypatch, observer):
    """Mutation (run at CP-3 in a scratch run and CAUGHT; see the slice record): with `SKIP LOCKED` removed
    from the item lock the job waits for the
    start, so the second operation does not finish while the first is paused and this test fails."""
    scene = new_scene(funds=900)
    expired_ref = started_in_the_past(monkeypatch, scene)
    other = funded()
    results = pause_race(
        monkeypatch,
        observer,
        start_as(other, scene),
        tasks.release_expired_holds,
        owner=stock_locks,
        name="after_stock_locked",
        second_blocks=False,
    )
    assert results["first"][0] == "ok" and results["second"][1] == 0  # skipped at once, nothing released
    assert (
        scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [expired_ref]) == "PENDING"
    )
    assert committed(tasks.release_expired_holds) == 1  # the next run (committed, so the observer sees it)
    assert (
        scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [expired_ref]) == "EXPIRED"
    )
    assert counters(observer, scene.item.pk) == (10, 9, 1, 0)
    clean()


# --- R4: a double confirmation ----------------------------------------------------------------------------


@pytest.mark.srs("AT-RDM-07", "FR-RDM-16", "FR-API-6", scope="infrastructure")
def test_r4_two_sessions_with_different_keys_one_confirms_the_other_is_409(monkeypatch, observer):
    """Mutation (run at CP-3 in a scratch run and CAUGHT; see the slice record): with the state re-check
    removed, `settle()` and `note()` replay, and
    the DISPENSE meets `redemption_movement_one_resolution` as a 500, so this test fails; a double dispense is
    still impossible."""
    scene = new_scene()
    ref, _ = started(scene)
    results = pause_race(
        monkeypatch,
        observer,
        confirm_as(scene, ref),
        confirm_as(scene, ref),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["first"][1][1] is False
    assert results["second"][:3] == ("refused", 409, "VALIDATION_FAILED")
    assert entries(observer, scene, "REDEMPTION_DEBIT") == 1
    assert entries(observer, scene, "VENDOR_SETTLEMENT") == 1
    assert movements(observer, scene, "DISPENSE") == 1
    clean()


@pytest.mark.srs("AT-RDM-07", "FR-RDM-16", "FR-API-6", scope="infrastructure")
def test_r4_two_sessions_with_one_key_both_succeed_and_one_is_a_replay(monkeypatch, observer):
    scene = new_scene()
    ref, _ = started(scene)
    key = new_key()
    results = pause_race(
        monkeypatch,
        observer,
        confirm_as(scene, ref, key=key),
        confirm_as(scene, ref, key=key),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["first"][1] == (ref, False) and results["second"][1] == (ref, True)
    assert entries(observer, scene, "REDEMPTION_DEBIT") == 1
    assert movements(observer, scene, "DISPENSE") == 1
    clean()


# --- R7: rotation against a start, both orders -------------------------------------------------------------


def rotate(scene: Scene):
    def run():
        return stalls.rotate_qr(
            actor_id=scene.admin.pk, ref=scene.vendor.ref, reason="Race", correlation_id=uuid.uuid4()
        ).qr_token

    return run


@pytest.mark.srs("AT-RDM-03", "FR-RDM-10", scope="infrastructure")
def test_r7_rotation_first_then_a_start_with_the_old_payload_is_404(monkeypatch, observer):
    """Mutation (run at CP-3 in a scratch run and CAUGHT; see the slice record): without re-checking the
    token under the stall lock, the start with
    the old payload succeeds (201), so this test fails."""
    scene = new_scene()
    results = pause_race(
        monkeypatch,
        observer,
        rotate(scene),
        start_as(scene.participant.pk, scene),
        owner=stock_locks,
        name="lock_vendor",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:3] == ("refused", 404, "NOT_FOUND")
    assert count(observer, "redemption_redemption", "vendor_id = %s", scene.vendor.pk) == 0
    clean()


@pytest.mark.srs("AT-RDM-03", "FR-RDM-10", scope="infrastructure")
def test_r7_a_start_first_then_the_rotation_waits_and_the_start_stands(monkeypatch, observer):
    scene = new_scene()
    results = pause_race(
        monkeypatch,
        observer,
        start_as(scene.participant.pk, scene),
        rotate(scene),
        owner=stock_locks,
        name="after_stock_locked",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert (
        count(observer, "redemption_redemption", "state = 'PENDING' AND vendor_id = %s", scene.vendor.pk) == 1
    )
    assert counters(observer, scene.item.pk) == (10, 9, 1, 0)
    clean()


# --- R5: cancel against confirm; a write-off against a start for the last unit -----------------------------


def cancel_as(scene: Scene, ref: str):
    def run():
        outcome = flow.cancel(
            participant=Account.objects.get(pk=scene.participant.pk), ref=ref, correlation_id=uuid.uuid4()
        )
        return (outcome.ref, outcome.replayed)

    return run


@pytest.mark.srs("FR-RDM-15", "FR-RDM-16", scope="infrastructure")
def test_r5_cancel_first_then_the_confirmation_is_409(monkeypatch, observer):
    scene = new_scene()
    ref, _ = started(scene)
    results = pause_race(
        monkeypatch,
        observer,
        cancel_as(scene, ref),
        confirm_as(scene, ref),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["first"][0] == "ok" and results["second"][:3] == ("refused", 409, "VALIDATION_FAILED")
    assert scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [ref]) == "CANCELLED"
    assert counters(observer, scene.item.pk) == (10, 10, 0, 0)
    assert entries(observer, scene, "REDEMPTION_DEBIT") == 0
    clean()


@pytest.mark.srs("FR-RDM-15", "FR-RDM-16", scope="infrastructure")
def test_r5_confirm_first_then_the_cancellation_is_409(monkeypatch, observer):
    scene = new_scene()
    ref, _ = started(scene)
    results = pause_race(
        monkeypatch,
        observer,
        confirm_as(scene, ref),
        cancel_as(scene, ref),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["first"][0] == "ok" and results["second"][:3] == ("refused", 409, "VALIDATION_FAILED")
    assert "state" in results["second_errors"]
    assert counters(observer, scene.item.pk) == (10, 9, 0, 1)
    assert entries(observer, scene, "REDEMPTION_DEBIT") == 1
    clean()


def write_off(scene: Scene, quantity: int):
    def run():
        movement, item, _ = inventory.adjust_stock(
            actor_id=scene.admin.pk,
            item_ref=scene.item.ref,
            data={"kind": "WRITE_OFF", "quantity": quantity, "reason": "Damaged"},
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        )
        return item.stock_remaining

    return run


@pytest.mark.srs("FR-RDM-21", "FR-RDM-22", scope="infrastructure")
def test_r5_a_start_for_the_last_unit_first_then_the_write_off_is_409(monkeypatch, observer):
    scene = new_scene(stock=1)
    results = pause_race(
        monkeypatch,
        observer,
        start_as(scene.participant.pk, scene),
        write_off(scene, 1),
        owner=stock_locks,
        name="after_stock_locked",
    )
    assert results["first"][0] == "ok"
    assert (
        results["second"][:3] == ("refused", 409, "VALIDATION_FAILED")
        and "quantity" in results["second_errors"]
    )
    assert counters(observer, scene.item.pk) == (1, 0, 1, 0)
    clean()


@pytest.mark.srs("FR-RDM-21", "FR-RDM-22", scope="infrastructure")
def test_r5_a_write_off_of_the_last_unit_first_then_the_start_is_out_of_stock(monkeypatch, observer):
    scene = new_scene(stock=1)
    results = pause_race(
        monkeypatch,
        observer,
        write_off(scene, 1),
        start_as(scene.participant.pk, scene),
        owner=stock_locks,
        name="lock_item",
    )
    assert results["first"] == ("ok", 0) and results["second"][:3] == ("refused", 409, "OUT_OF_STOCK")
    assert counters(observer, scene.item.pk) == (0, 0, 0, 0)
    clean()


# --- R6: suspension of the stall against a confirmation, both orders ---------------------------------------


def set_state(scene: Scene, state: str):
    def run():
        return stalls.set_state(
            actor_id=scene.admin.pk,
            ref=scene.vendor.ref,
            state=state,
            reason="Race",
            correlation_id=uuid.uuid4(),
        ).state

    return run


@pytest.mark.srs("AT-RDM-10", "FR-RDM-7", scope="infrastructure")
def test_r6_the_suspension_first_then_the_confirmation_is_vendor_suspended(monkeypatch, observer):
    """Mutation (run at CP-3 in a scratch run and CAUGHT; see the slice record): reading the stall without
    `FOR SHARE` lets the confirmation succeed
    after the suspension commits, so this test fails."""
    scene = new_scene()
    ref, _ = started(scene)
    results = pause_race(
        monkeypatch,
        observer,
        set_state(scene, "SUSPENDED"),
        confirm_as(scene, ref),
        owner=stock_locks,
        name="lock_vendor",
    )
    assert results["first"] == ("ok", "SUSPENDED") and results["second"][:3] == (
        "refused",
        409,
        "VENDOR_SUSPENDED",
    )
    assert scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [ref]) == "PENDING"
    clean()


@pytest.mark.srs("AT-RDM-10", "FR-RDM-7", scope="infrastructure")
def test_r6_the_confirmation_first_then_the_stall_is_suspended(monkeypatch, observer):
    scene = new_scene()
    ref, _ = started(scene)
    results = pause_race(
        monkeypatch,
        observer,
        confirm_as(scene, ref),
        set_state(scene, "SUSPENDED"),
        owner=stock_locks,
        name="after_stock_locked",
    )
    assert results["first"][0] == "ok" and results["second"] == ("ok", "SUSPENDED")
    assert scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [ref]) == "CONFIRMED"
    assert (
        scalar(observer, "SELECT state FROM redemption_vendor WHERE id = %s", [scene.vendor.pk])
        == "SUSPENDED"
    )
    clean()


# --- R9: two job runs at once ------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-14", "FR-LDG-19", scope="infrastructure")
def test_r9_two_job_runs_at_once_release_each_hold_once(monkeypatch, observer):
    scene = new_scene(funds=900)
    refs = [started_in_the_past(monkeypatch, scene) for _ in range(3)]
    out = run_pair(tasks.release_expired_holds, tasks.release_expired_holds)
    assert out["first"][0] == "ok" and out["second"][0] == "ok", out
    tail = committed(tasks.release_expired_holds)  # whatever a busy run skipped
    assert out["first"][1] + out["second"][1] + tail == 3
    for ref in refs:
        assert scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [ref]) == "EXPIRED"
    assert movements(observer, scene, "RETURN") == 3
    assert counters(observer, scene.item.pk) == (10, 10, 0, 0)
    clean()


# --- R10: confirmation against the suspension of the participant -------------------------------------------


def suspend_participant(scene: Scene):
    def run():
        return staff_accounts.suspend(
            scene.participant.pk,
            reason="Race",
            actor=Account.objects.get(pk=scene.admin.pk),
            source_address=None,
        ).state

    return run


@pytest.mark.srs("FR-RDM-13", "FR-RDM-14", scope="infrastructure")
def test_r10_the_confirmation_first_then_the_suspension_waits_for_it(monkeypatch, observer):
    scene = new_scene()
    ref, _ = started(scene)
    results = pause_race(
        monkeypatch,
        observer,
        confirm_as(scene, ref),
        suspend_participant(scene),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["first"][0] == "ok" and results["second"] == ("ok", "SUSPENDED")
    assert scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [ref]) == "CONFIRMED"
    clean()


@pytest.mark.srs("FR-RDM-13", "SD-114", scope="infrastructure")
def test_r10_the_suspension_first_then_the_confirmation_still_goes_through(monkeypatch, observer):
    """RD-9 (SD-114 (2)): a redemption placed while the participant was ACTIVE is confirmed after they are
    suspended; no deadlock."""
    scene = new_scene()
    ref, _ = started(scene)
    admin_pk = scene.admin.pk
    results = pause_race(
        monkeypatch,
        observer,
        suspend_participant(scene),
        confirm_as(scene, ref),
        owner=staff_accounts,
        name="invalidate_account_sessions",
    )
    assert admin_pk and results["first"] == ("ok", "SUSPENDED") and results["second"][0] == "ok"
    assert scalar(observer, "SELECT state FROM redemption_redemption WHERE ref = %s", [ref]) == "CONFIRMED"
    clean()


# --- R11: four threads, random operations, the TD-22 production values -------------------------------------


@pytest.mark.srs("FR-RDM-21", "FR-RDM-16", "FR-LDG-9", scope="infrastructure")
def test_r11_four_threads_of_random_operations_leave_both_verifiers_clean(production_timeouts, observer):
    committed(lambda: PlatformSettings.objects.filter(pk=1).update(redemption_starts_per_participant=100_000))
    scenes = [new_scene(stock=6, funds=600), new_scene(stock=6, funds=600)]
    people = [scenes[0].participant.pk, scenes[1].participant.pk, funded(600)]
    errors: list[str] = []

    def worker(seed: int):
        rng = random.Random(seed)  # noqa: S311  (seeded generator, not cryptography)
        try:
            for _ in range(25):
                scene = rng.choice(scenes)
                op = rng.choice(["start", "start", "cancel", "confirm"])
                try:
                    if op == "start":
                        start_as(rng.choice(people), scene)()
                        continue
                    row = Redemption.objects.filter(state="PENDING", vendor_id=scene.vendor.pk).first()
                    if row is None:
                        continue
                    if op == "cancel":
                        flow.cancel(
                            participant=Account.objects.get(pk=row.participant_id),
                            ref=row.ref,
                            correlation_id=uuid.uuid4(),
                        )
                    else:
                        confirm_as(scene, row.ref)()
                except ApiError as refusal:
                    if refusal.status >= 500:
                        errors.append(f"{op}: {refusal.status}")
                except Exception as exc:  # noqa: BLE001  (reported to the test)
                    errors.append(f"{op}: {exc!r}")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(seed,), name=f"w{seed}") for seed in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(120)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []
    clean()
