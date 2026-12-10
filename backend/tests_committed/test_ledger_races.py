# ruff: noqa: S101, S608, S311  (test assertions; fixed SQL text; seeded generators)
"""The ledger engine under concurrency, on real worker connections that commit (4.4a plan section 12.1;
reviews
M-1, M-2, H-1). Run as its own session: `pytest tests_committed`.

Each race uses NEW participants (ledger rows can never be deleted, LG-3) and cleans up only what it may: the
settings row (restored as the owner role). Every state is read through the `observer` connection (autocommit,
outside every transaction) or on a fresh worker connection, never the test's own. Races pause worker `first`
while it holds its locks and check that `second` is blocked by it (or, for the skip-locked job, finishes
on its
own), then release it and check one serial outcome and that nothing deadlocked.

MUTATIONS. Where this file builds the mutation itself (races 3 and 9, review M-2) the mutated run is a
test of its
own that asserts the failure. The other mutations named in the plan are listed in each docstring as
"expected":
they were not run when this file was written (the author had no database), and the slice record must say
which were
run. Race 13 runs races 1 and 4 again with the production timeout values."""

from __future__ import annotations

import threading
import traceback
from datetime import timedelta

import pytest
from django.db import OperationalError, connection, connections
from django.db.backends.signals import connection_created
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import force_authenticate

from apps.accounts.models import Account, AccountState
from apps.accounts.services import staff_accounts
from apps.core.db.retry import sqlstate_of
from apps.festival.models import PlatformSettings
from apps.ledger import clock, engine, locks, releasers, selectors, sources, tasks, verify
from apps.ledger import views as ledger_views
from apps.ledger.errors import LedgerRefusal
from apps.ledger.models import Hold
from apps.ledger.types import EntryType, HoldKind
from tests.db_guard import connect_guarded
from tests.ledger.helpers import cid, credit, hold, make_participant, posting, src
from tests_committed.race import Pause, _run, active_admin, committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-LDG-6", "FR-LDG-9", "FR-LDG-19", scope="infrastructure"),
]
sources.register("probe", "A test-only business event")


@pytest.fixture(autouse=True)
def _probe_releaser():
    """The default releaser is registered only in tests (releasers fail closed); this suite does not load
    tests/ledger/conftest.py."""
    releasers.register("probe", releasers.default_releaser)
    yield
    releasers.unregister("probe")


@pytest.fixture(autouse=True)
def _lock_timeout():
    """No test can hang on a lock: every connection opened meanwhile gives up after 25 s."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


@pytest.fixture(autouse=True)
def cleanup(observer):
    yield
    observer.execute("SET lock_timeout = '15s'")
    observer.execute("UPDATE festival_platformsettings SET coin_expiry_at = NULL WHERE id = 1")


@pytest.fixture
def production_timeouts():
    """Race 13: the TD-22 values, applied to every connection a worker opens."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '15s'")
            cursor.execute("SET statement_timeout = '30s'")
            cursor.execute("SET idle_in_transaction_session_timeout = '180s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


# --- Setup and helpers -------------------------------------------------------------------------------------


def funded(amount: int = 100) -> int:
    pk = committed(lambda: make_participant().pk)
    committed(lambda: credit(pk, amount))
    return pk


def attempt(fn):
    try:
        return ("done", fn())
    except LedgerRefusal as refusal:
        return ("refused", refusal.reason.value)


def place(pk: int, amount: int, kind: HoldKind):
    return lambda: attempt(lambda: hold(pk, amount, kind).id)


def settle(pk: int, hold_id: int):
    def run():
        with posting([pk]) as session:
            return session.settle(hold_id=hold_id, correlation_id=cid()).id

    return lambda: attempt(run)


def expired_hold(monkeypatch, pk: int, amount: int = 30) -> int:
    past = timezone.now() - timedelta(minutes=90)
    with monkeypatch.context() as patched:
        patched.setattr(clock, "posting_instant", lambda: past)
        return committed(lambda: hold(pk, amount, HoldKind.REDEMPTION).id)


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def active_holds(observer, pk: int) -> int:
    return scalar(
        observer, "SELECT count(*) FROM ledger_hold WHERE participant_id = %s AND state = 'ACTIVE'", [pk]
    )


def clean(*pks: int) -> None:
    assert committed(lambda: verify.problems(list(pks))) == []


def run_pair(first, second) -> dict:
    """Two workers released together by a barrier; their results, or their errors, by name."""
    out: dict = {}
    start = threading.Barrier(2, timeout=10)

    def worker(name, fn):
        try:
            start.wait()
            out[name] = ("ok", fn())
        except BaseException as exc:  # noqa: BLE001  (reported to the test)
            out[name] = ("error", repr(exc), traceback.format_exc())
        finally:
            connections.close_all()

    threads = [
        threading.Thread(target=worker, args=(n, f), name=n)
        for n, f in (("first", first), ("second", second))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(40)
    assert not any(t.is_alive() for t in threads), out
    return out


# --- Races 1, 2: the same balance, two spends (AT-PAY-10, FR-LDG-9) ----------------------------------------


def _race_1(monkeypatch, observer):
    pk = funded(100)
    results = pause_race(
        monkeypatch,
        observer,
        place(pk, 70, HoldKind.REDEMPTION),
        place(pk, 70, HoldKind.REDEMPTION),
        owner=locks,
        name="after_balances_locked",
    )
    assert results["first"][1][0] == "done"
    assert results["second"][1] == ("refused", "INSUFFICIENT_COINS")
    assert active_holds(observer, pk) == 1
    clean(pk)


@pytest.mark.srs("AT-PAY-10", "FR-LDG-9", scope="infrastructure")
def test_race_1_two_redemption_holds_of_70_on_100_exactly_one_succeeds(monkeypatch, observer):
    """Mutation (expected, not yet run): without the G3 lock the loser gets an IntegrityError on
    `ledger_entry_seq_key`, not the refusal (and the database still prevents the double spend)."""
    _race_1(monkeypatch, observer)


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_race_2_a_prediction_hold_and_a_redemption_hold_of_60_on_100_one_succeeds(monkeypatch, observer):
    pk = funded(100)
    results = pause_race(
        monkeypatch,
        observer,
        place(pk, 60, HoldKind.PREDICTION),
        place(pk, 60, HoldKind.REDEMPTION),
        owner=locks,
        name="after_balances_locked",
    )
    assert (results["first"][1][0], results["second"][1]) == ("done", ("refused", "INSUFFICIENT_COINS"))
    assert active_holds(observer, pk) == 1
    clean(pk)


# --- Race 3: the same key from two connections (FR-LDG-6) --------------------------------------------------


def _same_key(monkeypatch, observer):
    pk = committed(lambda: make_participant().pk)
    source = src()

    def post():
        return credit(pk, 50, EntryType.QUEST_REWARD, source).id

    return pk, pause_race(monkeypatch, observer, post, post, owner=locks, name="after_balances_locked")


@pytest.mark.srs("FR-LDG-6", "FR-LDG-5", scope="infrastructure")
def test_race_3_the_same_key_from_two_connections_gives_one_entry_and_one_balance_move(monkeypatch, observer):
    pk, results = _same_key(monkeypatch, observer)
    assert results["first"][1] == results["second"][1]
    assert scalar(observer, "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s", [pk]) == 1
    assert scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [pk]) == 50
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'coins.entry_written' AND participant_id ="
            " %s",
            [pk],
        )
        == 1
    )


@pytest.mark.srs("FR-LDG-6", "FR-LDG-5", scope="infrastructure")
def test_race_3_with_the_precheck_removed_the_constraint_still_gives_one_entry(monkeypatch, observer):
    monkeypatch.setattr(engine, "_find_by_key", lambda key: None)
    pk, results = _same_key(monkeypatch, observer)
    assert results["first"][1] == results["second"][1]
    assert scalar(observer, "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s", [pk]) == 1


@pytest.mark.srs("FR-LDG-6", "FR-LDG-5", scope="infrastructure")
def test_race_3_mutation_with_the_precheck_and_the_constraint_mapping_removed_fails(monkeypatch, observer):
    """Review M-2: the mutation bypasses the pre-check AND removes the constraint mapping, so the loser's
    IntegrityError is not turned into a replay."""
    monkeypatch.setattr(engine, "_find_by_key", lambda key: None)
    monkeypatch.setattr(engine, "constraint_of", lambda exc: "")
    with pytest.raises(RuntimeError, match="IntegrityError"):
        _same_key(monkeypatch, observer)


# --- Race 4: a settlement against the job's release of one hold (the job first, review Lows)
# ------------------


def _race_4(monkeypatch, observer):
    pk = funded(100)
    hold_id = expired_hold(monkeypatch, pk)
    results = pause_race(
        monkeypatch,
        observer,
        tasks.release_expired_holds,
        settle(pk, hold_id),
        owner=locks,
        name="after_balances_locked",
    )
    assert results["first"][1] == 1  # the job released it
    assert results["second"][1] == ("refused", "HOLD_NOT_ACTIVE")
    assert scalar(observer, "SELECT state FROM ledger_hold WHERE id = %s", [hold_id]) == "RELEASED"
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_ledgerentry WHERE linked_entry_id ="
            " (SELECT hold_entry_id FROM ledger_hold WHERE id = %s)",
            [hold_id],
        )
        == 1
    )
    clean(pk)


@pytest.mark.srs("FR-LDG-19", "FR-LDG-9", scope="infrastructure")
def test_race_4_a_settlement_against_the_expiry_job_gives_one_resolution(monkeypatch, observer):
    """Mutation (expected, not yet run): removing the ACTIVE re-check makes the settlement insert a second
    resolution, which `ledger_entry_one_resolution` refuses, so this test fails on the 500-class
    IntegrityError."""
    _race_4(monkeypatch, observer)


# --- Race 5: the job while a spend holds the balance row (review M-1) --------------------------------------


@pytest.mark.srs("FR-LDG-19", scope="infrastructure")
def test_race_5_the_job_skips_a_busy_balance_at_once_and_the_next_run_releases_the_hold(
    monkeypatch, observer
):
    """Mutation (expected, not yet run): removing SKIP LOCKED makes the job wait, so `second` does not
    finish."""
    pk = funded(100)
    hold_id = expired_hold(monkeypatch, pk)
    results = pause_race(
        monkeypatch,
        observer,
        place(pk, 10, HoldKind.REDEMPTION),
        tasks.release_expired_holds,
        owner=locks,
        name="after_balances_locked",
        second_blocks=False,
    )
    assert results["second"][1] == 0  # skipped without waiting
    assert scalar(observer, "SELECT state FROM ledger_hold WHERE id = %s", [hold_id]) == "ACTIVE"
    assert committed(tasks.release_expired_holds) == 1
    assert scalar(observer, "SELECT state FROM ledger_hold WHERE id = %s", [hold_id]) == "RELEASED"
    clean(pk)


@pytest.mark.srs("FR-LDG-19", scope="infrastructure")
def test_race_5_variant_the_job_skips_after_the_postings_update_without_waiting(monkeypatch, observer):
    """Review M-1: the pause is AFTER the posting has updated the balance row, where an
    `INSERT ... ON CONFLICT DO NOTHING` would wait for it. Mutation (expected, not yet run): that insert."""
    pk = funded(100)
    hold_id = expired_hold(monkeypatch, pk)
    pause, original = Pause(), engine.fault_point

    def wrapper(name):
        original(name)
        if name == "balance_updated":
            pause.stop()

    monkeypatch.setattr(engine, "fault_point", wrapper)
    results = _run(
        pause,
        place(pk, 10, HoldKind.REDEMPTION),
        tasks.release_expired_holds,
        second_waits=None,
        what="after the posting's balance update",
    )
    assert results["second"][1] == 0
    assert scalar(observer, "SELECT state FROM ledger_hold WHERE id = %s", [hold_id]) == "ACTIVE"
    monkeypatch.setattr(engine, "fault_point", original)
    assert committed(tasks.release_expired_holds) == 1
    clean(pk)


# --- Race 6: two job runs at once --------------------------------------------------------------------------


@pytest.mark.srs("FR-LDG-19", scope="infrastructure")
def test_race_6_two_job_runs_at_once_release_each_hold_once(monkeypatch, observer):
    pk = funded(100)
    holds = [expired_hold(monkeypatch, pk, 10) for _ in range(3)]
    out = run_pair(tasks.release_expired_holds, tasks.release_expired_holds)
    assert all(v[0] == "ok" for v in out.values()), out
    committed(tasks.release_expired_holds)  # whatever one run skipped because the other held the balance
    for hold_id in holds:
        assert scalar(observer, "SELECT state FROM ledger_hold WHERE id = %s", [hold_id]) == "RELEASED"
        assert (
            scalar(
                observer,
                "SELECT count(*) FROM ledger_ledgerentry WHERE linked_entry_id = (SELECT hold_entry_id"
                " FROM ledger_hold WHERE id = %s)",
                [hold_id],
            )
            == 1
        )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'coins.entry_written' AND participant_id ="
            " %s AND metadata->>'type' = 'REDEMPTION_RETURN'",
            [pk],
        )
        == 3
    )
    clean(pk)


# --- Race 7: a posting against the participant's suspension, both orders -----------------------------------


@pytest.mark.srs("FR-LDG-9", "FR-RBAC-3", scope="infrastructure")
def test_race_7_suspension_first_the_posting_is_refused_as_not_active(monkeypatch, observer):
    """Mutation (expected, not yet run): skipping the G1 lock lets the posting succeed after the
    suspension."""
    from apps.accounts import passwords

    pk, admin = funded(100), active_admin()
    results = pause_race(
        monkeypatch,
        observer,
        lambda: (
            staff_accounts.suspend(
                pk, reason="race", actor=Account.objects.get(pk=admin), source_address=None
            ).pk
        ),
        place(pk, 10, HoldKind.REDEMPTION),
        owner=passwords,
        name="revoke_issued_credentials",
    )
    assert results["second"][1] == ("refused", "ACCOUNT_NOT_ACTIVE")
    assert (
        scalar(observer, "SELECT state FROM accounts_account WHERE id = %s", [pk]) == AccountState.SUSPENDED
    )
    assert active_holds(observer, pk) == 0


@pytest.mark.srs("FR-LDG-9", "FR-RBAC-3", scope="infrastructure")
def test_race_7_posting_first_both_complete_and_nothing_deadlocks(monkeypatch, observer):
    pk, admin = funded(100), active_admin()
    results = pause_race(
        monkeypatch,
        observer,
        place(pk, 10, HoldKind.REDEMPTION),
        lambda: (
            staff_accounts.suspend(
                pk, reason="race", actor=Account.objects.get(pk=admin), source_address=None
            ).pk
        ),
        owner=locks,
        name="after_balances_locked",
    )
    assert results["first"][1][0] == "done" and results["second"][1] == pk
    assert (
        scalar(observer, "SELECT state FROM accounts_account WHERE id = %s", [pk]) == AccountState.SUSPENDED
    )
    assert (
        active_holds(observer, pk) == 1
    )  # the posting won and a hold placed before a suspension still resolves
    clean(pk)


# --- Race 8: a posting while another connection holds the account FOR NO KEY UPDATE (the SMTP hold) --------


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_race_8_a_posting_completes_while_the_participant_row_is_held_for_no_key_update(observer):
    """Mutation (expected, not yet run): locking the participant FOR SHARE makes the posting wait for the
    holder, so `committed` times out."""
    db = connection.settings_dict
    pk = committed(lambda: make_participant().pk)
    holder = connect_guarded(
        host=db["HOST"], port=db["PORT"], dbname=db["NAME"], user=db["USER"], password=db["PASSWORD"]
    )
    try:
        holder.execute("SELECT id FROM accounts_account WHERE id = %s FOR NO KEY UPDATE", [pk])
        entry_id = committed(lambda: credit(pk, 5, EntryType.QUEST_REWARD).id)
        assert entry_id
    finally:
        holder.rollback()
        holder.close()
    assert scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [pk]) == 5


# --- Race 9: multi-participant postings (A, B) and (B, A) (review M-2) --------------------------------------


def _two_postings(order_one, order_two):
    def post(order):
        def run():
            with posting(list(order)) as session:
                for pk in order:
                    session.credit(
                        participant=pk,
                        type=EntryType.QUEST_REWARD,
                        amount=1,
                        source=src(),
                        correlation_id=cid(),
                    )
            return "done"

        return run

    return post(order_one), post(order_two)


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_race_9_postings_for_a_b_and_b_a_both_complete_without_a_deadlock(monkeypatch, observer):
    a, b = funded(10), funded(10)
    first, second = _two_postings((a, b), (b, a))
    results = pause_race(monkeypatch, observer, first, second, owner=locks, name="after_balances_locked")
    assert (results["first"][1], results["second"][1]) == ("done", "done")
    assert scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [a]) == 12
    clean(a, b)


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_race_9_mutation_g3_in_argument_order_deadlocks_with_retries_disabled(monkeypatch, observer):
    """Review M-2, L-2. HONEST SCOPE: this test replaces `locks.lock_balances` with a replica that locks
    in the
    caller's order (a barrier after the first row, so each worker holds one), and runs with no
    `retry_on_conflict`. It therefore proves only that PostgreSQL detects the cycle (exactly one 40P01 victim,
    the survivor completes); it does NOT test the engine's own code. What catches an engine that locks in
    argument order is `tests/ledger/test_lock_guard.py::test_locks_are_taken_in_ascending_order_whatever_the_
    argument_order`, which reads the statements `lock()` really issues."""
    a, b = funded(10), funded(10)
    local, barrier = threading.local(), threading.Barrier(2, timeout=10)

    def argument_order(participants, *, skip_locked):
        first = True
        with connection.cursor() as cursor:
            for pk in local.order:
                cursor.execute(
                    "SELECT participant_id FROM ledger_balance WHERE participant_id = %s FOR NO KEY UPDATE",
                    [pk],
                )
                if first:
                    first = False
                    barrier.wait()
        return True

    monkeypatch.setattr(locks, "lock_balances", argument_order)
    post_one, post_two = _two_postings((a, b), (b, a))

    def counted(order, post):
        def run():
            local.order = order
            try:
                return post()
            except OperationalError as exc:
                return sqlstate_of(exc)

        return run

    out = run_pair(counted((a, b), post_one), counted((b, a), post_two))
    states = sorted(str(v[1]) for v in out.values())
    assert states == ["40P01", "done"], out  # exactly one deadlock victim; the survivor completed


# --- Race 10: the balance read is one committed state (review: the 4.3 race 13 pattern) ---------------------


@pytest.mark.srs("FR-API-25", "FR-TOP-21", scope="infrastructure")
def test_race_10_the_balance_body_is_one_committed_state_while_a_hold_and_the_expiry_commit(
    monkeypatch, observer
):
    """Mutation (expected, not yet run): removing `read_snapshot` from the view lets the body mix the balance
    read before the commit with the settings read after it (spending_closed true beside held 0)."""
    pk = funded(100)
    account = committed(lambda: Account.objects.get(pk=pk))
    factory = RequestFactory()

    def read():
        request = factory.get("/api/coins/balance")
        force_authenticate(request, user=account)
        return ledger_views.BalanceView.as_view()(request).data

    def commit_a_hold_and_close_spending():
        hold(pk, 40, HoldKind.REDEMPTION)
        PlatformSettings.objects.filter(pk=1).update(coin_expiry_at=timezone.now() - timedelta(minutes=1))
        return "committed"

    results = pause_race(
        monkeypatch,
        observer,
        read,
        commit_a_hold_and_close_spending,
        owner=selectors,
        name="balance_row",
        second_blocks=False,
    )
    body = results["first"][1]
    assert (body["confirmed_balance"], body["active_holds"], body["available_balance"]) == (100, 0, 100)
    assert (
        body["coin_expiry_at"] is None and body["spending_closed"] is False
    )  # all of it from before the commit
    after = committed(read)
    assert (after["active_holds"], after["spending_closed"]) == (40, True)


# --- Race 11: first postings for a new participant from two connections ------------------------------------


@pytest.mark.srs("FR-LDG-9", "FR-LDG-2", scope="infrastructure")
def test_race_11_two_first_postings_make_one_balance_row_and_seqs_1_and_2(monkeypatch, observer):
    """Mutation (expected, not yet run): removing `ON CONFLICT` gives a unique violation (a 500)."""
    pk = committed(lambda: make_participant().pk)

    def post():
        return credit(pk, 5, EntryType.QUEST_REWARD).seq

    results = pause_race(monkeypatch, observer, post, post, owner=locks, name="after_balances_locked")
    assert sorted([results["first"][1], results["second"][1]]) == [1, 2]
    assert scalar(observer, "SELECT count(*) FROM ledger_balance WHERE participant_id = %s", [pk]) == 1
    clean(pk)


# --- Race 13: races 1 and 4 again with the production timeout values (TD-22) --------------------------------


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_race_13_race_1_with_the_production_timeouts(monkeypatch, observer, production_timeouts):
    _race_1(monkeypatch, observer)


@pytest.mark.srs("FR-LDG-19", scope="infrastructure")
def test_race_13_race_4_with_the_production_timeouts(monkeypatch, observer, production_timeouts):
    _race_4(monkeypatch, observer)


# --- Race 15: 4 threads x 25 random operations over 2 participants -----------------------------------------


@pytest.mark.srs("FR-LDG-9", "FR-LDG-2", scope="infrastructure")
def test_race_15_random_operations_from_four_threads_leave_a_clean_ledger(observer):
    import random

    a, b = funded(500), funded(500)
    errors: list = []

    def operations(seed: int):
        rng = random.Random(seed)

        def one():
            pk = rng.choice((a, b))
            kind = rng.choice(("credit", "fee", "hold", "settle", "release", "both"))
            if kind == "credit":
                credit(pk, rng.randint(1, 20), EntryType.QUEST_REWARD)
            elif kind == "fee":
                with posting([pk]) as session:
                    session.debit(
                        participant=pk,
                        type=EntryType.CHALLENGE_ACCEPT_FEE,
                        amount=rng.randint(1, 30),
                        source=src(),
                        correlation_id=cid(),
                    )
            elif kind == "hold":
                hold(pk, rng.randint(1, 30), rng.choice(list(HoldKind)))
            elif kind in ("settle", "release"):
                ids = list(
                    Hold.objects.filter(participant_id=pk, state="ACTIVE").values_list("id", flat=True)
                )
                if ids:
                    with posting([pk]) as session:
                        getattr(session, kind)(hold_id=rng.choice(ids), correlation_id=cid())
            else:
                with posting([a, b]) as session:
                    for who in (a, b):
                        session.credit(
                            participant=who,
                            type=EntryType.QUEST_REWARD,
                            amount=1,
                            source=src(),
                            correlation_id=cid(),
                        )

        def run():
            try:
                for _ in range(25):
                    try:
                        engine.run(one)
                    except LedgerRefusal:
                        pass  # a refusal (funds, a hold resolved by another thread) is a normal outcome
            except BaseException:  # noqa: BLE001  (reported to the test)
                errors.append(traceback.format_exc())
            finally:
                connections.close_all()

        return run

    threads = [threading.Thread(target=operations(seed)) for seed in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(120)
    assert not any(t.is_alive() for t in threads)
    assert errors == []  # no 500-class error and no unretried 40P01
    clean(a, b)
