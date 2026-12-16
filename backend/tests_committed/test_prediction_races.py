# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""Prediction markets under concurrency, on real worker connections that commit (4.10 plan 11.1; adoption of
11 December). Run as its own session: `pytest tests_committed`.

Each race uses NEW participants, a new Admin and a new event (ledger rows can never be deleted) and reads
every state through the `observer` connection (autocommit, outside every transaction). Worker `first` is
paused at a named hook while it holds its locks, `second` must be seen blocked by it (or, with a `SKIP
LOCKED`, finish on its own), then `first` is released and one serial outcome is checked, with the ledger's
own checks (strict) clean for the participants.

Hooks: `service.after_market_locked` (a stake or an Admin action holds the market lock),
`locks.after_balances_locked` (G1 and G3 held), `settlement.after_participant_locked` (a participant's ledger
locks and the market lock held), and, for the lifecycle, `blockers.lock_gate_for_creation` and
`blockers.lock_gate_for_check` (the event's gate).

This suite does not load `tests/ledger/conftest.py`, so it registers the `probe` source and releaser itself.
Committed prediction rows are removed after each test (the guard triggers are disabled for that, on this
throwaway database only), so a later suite's cleanup of the events tables meets no foreign key from them.

MUTATIONS. A docstring says "run" only for a mutation that was run and failed the test as stated (races 1, 7
and 11, 11 December; the slice record has the output); every other one is "expected" and was NOT run.

Races of the plan: 1 a stake against an Admin close (both orders), 2 and 3 two stakes by one participant (the
funds, then the cumulative cap), 4 one Idempotency-Key from two connections, 5 two outcomes at once, 6 a stake
against a rate change (both orders), 7 a market opening against the move to RESULTS_PENDING (both orders),
8 a double declaration, 9 a settle against a void (both orders), 10 two apply runs, 11 the close job against a
stake in flight, 12 races 1 and 9 with the production timeouts set.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db.backends.signals import connection_created
from django.utils import timezone

from apps.accounts.models import Account
from apps.events import blockers
from apps.events import locks as event_locks
from apps.events.models import RegisterableEvent
from apps.ledger import engine, locks, releasers, sources, verify
from apps.predictions import hooks, service, settlement, tasks
from apps.predictions.models import Market
from apps.redemption import verify as redemption_verify
from tests.ledger.helpers import cid, credit, make_participant
from tests.redemption.world import make_scene
from tests_committed.race import active_admin, committed, pause_race
from tests_committed.test_event_races import _actor, category, new_event
from tests_committed.test_redemption_races import start_as

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-PRD-11", "FR-PRD-15", "FR-PRD-18", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _probe_source_and_releaser():
    sources.register("probe", "A test-only business event")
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


@pytest.fixture
def production_timeouts():
    """TD-22: the runtime role's values (a 15 s lock wait, a 30 s statement), set on every new connection."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '15s'")
            cursor.execute("SET statement_timeout = '30s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


@pytest.fixture(autouse=True)
def cleanup(observer):
    yield
    observer.execute("SET lock_timeout = '15s'")
    with observer.transaction():
        for table in ("predictions_stake", "predictions_outcome", "predictions_market"):
            observer.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
        observer.execute("DELETE FROM predictions_stake")
        observer.execute("DELETE FROM predictions_market")  # before the outcomes: `winner_fk` points at them
        observer.execute("DELETE FROM predictions_outcome")
        observer.execute(
            "SET CONSTRAINTS ALL IMMEDIATE"
        )  # ALTER TABLE refuses while a deferred event is pending
        for table in ("predictions_stake", "predictions_outcome", "predictions_market"):
            observer.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")
    # The events this module made go too, and the categories (the events suite's own cleanup would otherwise
    # meet a foreign key from our rows).
    with observer.transaction():
        observer.execute("SET CONSTRAINTS ALL DEFERRED")
        for table in (
            "events_scheduleslot",
            "events_eventoption",
            "events_eventeligiblecampus",
            "events_eventprerequisite",
            "events_eventstaffassignment",
            "events_eventslugalias",
            "events_eventconfigversion",
            "events_eventgate",
            "events_registerableevent",
        ):
            observer.execute(f"DELETE FROM {table}")
        observer.execute("DELETE FROM festival_eventcategory WHERE name LIKE 'Race %'")


# --- Setup and helpers (each setup runs on its own committed connection) -----------------------------------


BONUS_COUNT = (
    "SELECT count(*) FROM ledger_ledgerentry WHERE type = 'PREDICTION_BONUS' AND participant_id = %s"
)
APPLIED_COUNT = (
    "SELECT count(*) FROM audit_auditlog WHERE action = 'predictions.resolution_applied' AND target_id = %s"
)
ACTIVE_COUNT = (
    "SELECT count(*) FROM predictions_stake s JOIN predictions_market m ON m.id = s.market_id "
    "WHERE m.ref = %s AND s.state = 'ACTIVE'"
)


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def world(*, funds: int = 500, people: int = 1, **market) -> dict:
    """An Admin, a PUBLISHED event, an OPEN market, and `people` participants with `funds` coins each."""
    admin = active_admin()
    event = new_event(admin, category_id=category(), **_window())
    committed(lambda: _publish(admin, event))
    holders = [committed(lambda: _participant(funds)) for _ in range(people)]
    data = {
        "event_id": event,
        "question": "Who wins the race?",
        "description": "",
        "min_stake": 10,
        "max_stake": market.pop("max_stake", 200),
        "opens_at": (timezone.now() - timedelta(hours=1)).isoformat(),
        "closes_at": (timezone.now() + timedelta(hours=2)).isoformat(),
        "outcomes": [{"label": "Alpha", "bonus_rate": "1.50"}, {"label": "Beta", "bonus_rate": "2.00"}],
        **market,
    }
    ref = committed(lambda: _open(admin, data))
    return {"admin": admin, "event": event, "ref": ref, "people": holders}


def _window() -> dict:
    now = timezone.now()
    return {
        "registration_opens_at": (now + timedelta(days=1)).isoformat(),
        "registration_closes_at": (now + timedelta(days=10)).isoformat(),
    }


def _publish(admin: int, event: int) -> None:
    from apps.events import lifecycle

    lifecycle.transition(
        event,
        "PUBLISHED",
        expected_state="DRAFT",
        actor=_actor(admin),
        reason="Race setup",
        correlation_id=cid(),
    )


def _participant(funds: int) -> int:
    account = make_participant()
    credit(account.pk, funds)
    return account.pk


def _open(admin: int, data: dict) -> str:
    market = service.create_market(actor_id=admin, data=data, correlation_id=cid()).market
    return service.open_market(
        actor_id=admin, ref=market.ref, revision=market.revision, correlation_id=cid()
    ).market.ref


def revision_of(ref: str) -> int:
    return Market.objects.get(ref=ref).revision


def do_stake(
    pid: int, ref: str, *, outcome: int = 1, amount: int = 30, key: str | None = None, basis: int = 1
):
    """A callable staking; returns ("staked", replayed). An `ApiError` becomes the harness's refusal."""

    def run():
        out = service.place_stake(
            participant_id=pid,
            market_ref=ref,
            outcome=outcome,
            amount=amount,
            basis_version=basis,
            request_key=key or "key-" + uuid.uuid4().hex[:16],
            correlation_id=cid(),
        )
        return "staked", out.replayed

    return run


def do_close(admin: int, ref: str):
    def run():
        out = service.close_market(
            actor_id=admin, ref=ref, revision=revision_of(ref), reason="Race", correlation_id=cid()
        )
        return "closed", out.market.state

    return run


def do_edit_rates(admin: int, ref: str, rates=("1.75", "2.00")):
    def run():
        out = service.update_market(
            actor_id=admin,
            ref=ref,
            data={
                "revision": revision_of(ref),
                "reason": "Race",
                "outcomes": [
                    {"outcome": 1, "bonus_rate": rates[0]},
                    {"outcome": 2, "bonus_rate": rates[1]},
                ],
            },
            correlation_id=cid(),
        )
        return "edited", out.market.basis_version

    return run


def do_declare(admin: int, ref: str, *, winner: int | None, revision: int):
    def run():
        out = service.declare(
            actor_id=admin,
            ref=ref,
            revision=revision,
            winning_outcome=winner,
            reason=None if winner else "Race void",
            void=winner is None,
            correlation_id=cid(),
        )
        return "declared", out.status, out.replayed

    return run


def close_and_finalise(w: dict) -> int:
    """Close the market and move its event to ADMIN_FINALIZED (directly: 4.6f owns that edge); returns the
    market's revision after the close."""

    def run():
        service.close_market(
            actor_id=w["admin"],
            ref=w["ref"],
            revision=revision_of(w["ref"]),
            reason="Race",
            correlation_id=cid(),
        )
        RegisterableEvent.objects.filter(pk=w["event"]).update(state="ADMIN_FINALIZED")
        return revision_of(w["ref"])

    return committed(run)


def state_of(observer, ref: str) -> str:
    return scalar(observer, "SELECT state FROM predictions_market WHERE ref = %s", [ref])


def stakes_of(observer, ref: str, pid: int | None = None) -> int:
    sql = (
        "SELECT count(*) FROM predictions_stake s JOIN predictions_market m ON m.id = s.market_id "
        "WHERE m.ref = %s"
    )
    return scalar(
        observer, sql + (" AND s.participant_id = %s" if pid else ""), [ref, *([pid] if pid else [])]
    )


def held(observer, pid: int) -> int:
    return scalar(observer, "SELECT held FROM ledger_balance WHERE participant_id = %s", [pid])


def balance(observer, pid: int) -> int:
    return scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [pid])


def clean(*pids: int) -> None:
    assert committed(lambda: verify.problems(list(pids), strict_corrections=True)) == []


def at_market(monkeypatch, observer, first, second, **options):
    return pause_race(
        monkeypatch, observer, first, second, owner=service, name="after_market_locked", **options
    )


def at_balances(monkeypatch, observer, first, second, **options):
    return pause_race(
        monkeypatch, observer, first, second, owner=locks, name="after_balances_locked", **options
    )


def refused(results: dict, who: str, status: int, code: str, field: str) -> None:
    assert results[who] == ("refused", status, code), results
    assert list(results[f"{who}_errors"]) == [field], results


# --- Race 1 (and 12): a stake against an Admin close, both orders ------------------------------------------


@pytest.mark.parametrize("timeouts", [False, True], ids=["default", "production-timeouts"])
def test_race_1_a_stake_that_holds_the_market_first_stands_and_the_close_waits_for_it(
    monkeypatch, observer, request, timeouts
):
    """Stake first: the close waits (the stake's `FOR SHARE` conflicts with the close's `FOR NO KEY UPDATE`),
    then CLOSED, and the stake stands. Mutation (run, 11 December): taking the market `FOR KEY SHARE` in the
    stake does not block the close, so `at_market` fails (the second is never seen waiting); both orders of
    race 1 and race 11 failed."""
    if timeouts:
        request.getfixturevalue("production_timeouts")
    w = world()
    pid = w["people"][0]
    results = at_market(monkeypatch, observer, do_stake(pid, w["ref"]), do_close(w["admin"], w["ref"]))
    assert results["first"] == ("ok", ("staked", False)) and results["second"] == ("ok", ("closed", "CLOSED"))
    assert state_of(observer, w["ref"]) == "CLOSED" and stakes_of(observer, w["ref"]) == 1
    assert held(observer, pid) == 30
    clean(pid)


@pytest.mark.parametrize("timeouts", [False, True], ids=["default", "production-timeouts"])
def test_race_1_a_close_that_holds_the_market_first_refuses_the_stake_market_closed(
    monkeypatch, observer, request, timeouts
):
    if timeouts:
        request.getfixturevalue("production_timeouts")
    w = world()
    pid = w["people"][0]
    results = at_market(monkeypatch, observer, do_close(w["admin"], w["ref"]), do_stake(pid, w["ref"]))
    assert results["first"] == ("ok", ("closed", "CLOSED"))
    refused(results, "second", 409, "MARKET_CLOSED", "market")
    assert stakes_of(observer, w["ref"]) == 0 and held(observer, pid) == 0
    clean(pid)


# --- Races 2, 3, 5: one participant's stakes are serialised at G3 ------------------------------------------


def test_race_2_two_stakes_on_two_markets_against_the_funds_give_one_stake_and_one_refusal(
    monkeypatch, observer
):
    """70 + 70 against 100. Mutation (expected, not yet run): reading the available balance before `lock()`
    lets
    both through, and `ledger_entry_balance_bounds` refuses the second hold (a 500 the harness reports)."""
    w = world(funds=100)
    other = committed(lambda: _open(w["admin"], _second_market(w)))
    pid = w["people"][0]
    results = at_balances(
        monkeypatch,
        observer,
        do_stake(pid, w["ref"], amount=70),
        do_stake(pid, other, amount=70),
    )
    assert results["first"] == ("ok", ("staked", False))
    refused(results, "second", 409, "INSUFFICIENT_COINS", "amount")
    assert held(observer, pid) == 70 and balance(observer, pid) == 100
    clean(pid)


def _second_market(w: dict) -> dict:
    now = timezone.now()
    return {
        "event_id": w["event"],
        "question": "A second race?",
        "description": "",
        "min_stake": 10,
        "max_stake": 200,
        "opens_at": (now - timedelta(hours=1)).isoformat(),
        "closes_at": (now + timedelta(hours=2)).isoformat(),
        "outcomes": [{"label": "A", "bonus_rate": "1.00"}, {"label": "B", "bonus_rate": "1.00"}],
    }


def test_race_3_two_stakes_on_one_market_against_the_cumulative_cap_give_one_refusal(monkeypatch, observer):
    """60 + 60 against a cap of 100. Mutation (expected, not yet run): summing the stakes before `lock()` lets
    both through, so the second `STAKE_LIMIT_EXCEEDED` never comes."""
    w = world(max_stake=100)
    pid = w["people"][0]
    results = at_balances(
        monkeypatch, observer, do_stake(pid, w["ref"], amount=60), do_stake(pid, w["ref"], amount=60)
    )
    assert results["first"] == ("ok", ("staked", False))
    refused(results, "second", 409, "STAKE_LIMIT_EXCEEDED", "amount")
    assert stakes_of(observer, w["ref"], pid) == 1 and held(observer, pid) == 60
    clean(pid)


def test_race_4_one_idempotency_key_from_two_connections_gives_one_stake_and_one_replay(
    monkeypatch, observer
):
    """Mutation (expected, not yet run): removing the pre-check still passes (the unique key maps to a
    replay);
    removing the pre-check AND the mapping makes the second a 500."""
    w = world()
    pid = w["people"][0]
    key = "key-" + uuid.uuid4().hex[:16]
    results = at_balances(
        monkeypatch, observer, do_stake(pid, w["ref"], key=key), do_stake(pid, w["ref"], key=key)
    )
    assert results["first"] == ("ok", ("staked", False)) and results["second"] == ("ok", ("staked", True))
    assert stakes_of(observer, w["ref"], pid) == 1 and held(observer, pid) == 30
    clean(pid)


def test_race_5_two_outcomes_at_once_on_a_single_outcome_market_give_one_refusal(monkeypatch, observer):
    """Mutation (expected, not yet run): removing the service check leaves the exclusion constraint, which
    refuses with a 409 here only through the writer's mapping; the database still holds."""
    w = world()
    pid = w["people"][0]
    results = at_balances(
        monkeypatch, observer, do_stake(pid, w["ref"], outcome=1), do_stake(pid, w["ref"], outcome=2)
    )
    assert results["first"] == ("ok", ("staked", False))
    refused(results, "second", 409, "VALIDATION_FAILED", "outcome")
    assert stakes_of(observer, w["ref"], pid) == 1
    clean(pid)


# --- Race 6: a stake against a rate change (FR-PRD-4), both orders -----------------------------------------


def test_race_6_a_rate_change_that_holds_the_market_first_leaves_the_stake_a_stale_basis(
    monkeypatch, observer
):
    w = world()
    pid = w["people"][0]
    results = at_market(monkeypatch, observer, do_edit_rates(w["admin"], w["ref"]), do_stake(pid, w["ref"]))
    assert results["first"] == ("ok", ("edited", 2))
    refused(results, "second", 409, "VALIDATION_FAILED", "basis_version")
    assert stakes_of(observer, w["ref"]) == 0
    clean(pid)


def test_race_6_a_stake_that_holds_the_market_first_makes_the_rate_change_a_409(monkeypatch, observer):
    """Mutation (expected, not yet run): removing the 'stake exists' check lets the change reach
    `predictions_stake_basis_fk`, which refuses it as a 500."""
    w = world()
    pid = w["people"][0]
    results = at_market(monkeypatch, observer, do_stake(pid, w["ref"]), do_edit_rates(w["admin"], w["ref"]))
    assert results["first"] == ("ok", ("staked", False))
    refused(results, "second", 409, "VALIDATION_FAILED", "outcomes")
    assert scalar(observer, "SELECT basis_version FROM predictions_market WHERE ref = %s", [w["ref"]]) == 1
    clean(pid)


# --- Race 7: opening a market against the event's move to RESULTS_PENDING ----------------------------------


def _draft_market(w: dict) -> str:
    def run():
        return service.create_market(
            actor_id=w["admin"], data=_second_market(w), correlation_id=cid()
        ).market.ref

    return committed(run)


def _transition_to_results_pending(admin: int, event_id: int):
    """What 4.6f's transition will do, in its lock order: the event (G8), its gate (G8g), the blockers, the
    hooks, then the state."""

    def run():
        from django.db import transaction

        with transaction.atomic():
            event = event_locks.lock_event(event_id)
            blockers.lock_gate_for_check(event)
            hooks.close_open_markets(event)
            RegisterableEvent.objects.filter(pk=event_id).update(state="RESULTS_PENDING")
        return "moved", event_id

    return run


def do_open(admin: int, ref: str):
    def run():
        out = service.open_market(actor_id=admin, ref=ref, revision=revision_of(ref), correlation_id=cid())
        return "opened", out.market.state

    return run


def test_race_7_a_move_that_holds_the_gate_first_refuses_the_open_and_leaves_no_open_market(
    monkeypatch, observer
):
    """Mutation (run, 11 December): opening without `lock_gate_for_creation` ignores the gate, so the
    second is never seen waiting; both race-7 tests failed."""
    w = world()
    draft = _draft_market(w)
    results = pause_race(
        monkeypatch,
        observer,
        _transition_to_results_pending(w["admin"], w["event"]),
        do_open(w["admin"], draft),
        owner=blockers,
        name="lock_gate_for_check",
    )
    assert results["first"] == ("ok", ("moved", w["event"]))
    assert results["second"][:2] == ("refused", 409), results
    assert state_of(observer, draft) == "DRAFT" and state_of(observer, w["ref"]) == "CLOSED"
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM predictions_market WHERE state = 'OPEN' AND event_id = %s",
            [w["event"]],
        )
        == 0
    )


def test_race_7_an_open_that_holds_the_gate_first_is_closed_by_the_move(monkeypatch, observer):
    w = world()
    draft = _draft_market(w)
    results = pause_race(
        monkeypatch,
        observer,
        do_open(w["admin"], draft),
        _transition_to_results_pending(w["admin"], w["event"]),
        owner=blockers,
        name="lock_gate_for_creation",
    )
    assert results["first"] == ("ok", ("opened", "OPEN")) and results["second"] == (
        "ok",
        ("moved", w["event"]),
    )
    assert state_of(observer, draft) == "CLOSED" and state_of(observer, w["ref"]) == "CLOSED"
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM predictions_market WHERE state = 'OPEN' AND event_id = %s",
            [w["event"]],
        )
        == 0
    )


# --- Races 8, 9 (and 12): declarations ---------------------------------------------------------------------


def _staked(w: dict, amount: int = 30) -> int:
    pid = w["people"][0]
    committed(do_stake(pid, w["ref"], amount=amount))
    return pid


def test_race_8_two_declarations_of_the_same_winner_give_one_resolution_and_one_replay(monkeypatch, observer):
    w = world()
    pid = _staked(w)
    revision = close_and_finalise(w)
    results = at_market(
        monkeypatch,
        observer,
        do_declare(w["admin"], w["ref"], winner=1, revision=revision),
        do_declare(w["admin"], w["ref"], winner=1, revision=revision),
    )
    assert results["first"] == ("ok", ("declared", 202, False)), results
    assert results["second"] == ("ok", ("declared", 200, True)), results
    assert state_of(observer, w["ref"]) == "SETTLED"  # the commit hook applied it (eager worker)
    assert (
        scalar(
            observer,
            BONUS_COUNT,
            [pid],
        )
        == 1
    )
    assert balance(observer, pid) == 500 + 45
    clean(pid)


@pytest.mark.parametrize("timeouts", [False, True], ids=["default", "production-timeouts"])
@pytest.mark.parametrize(
    ("first_winner", "second_winner"),
    [(1, None), (None, 1), (1, 2)],
    ids=["settle-void", "void-settle", "two-winners"],
)
def test_races_8_and_9_a_settle_against_a_void_or_another_winner_leaves_exactly_one_resolution(
    monkeypatch, observer, request, timeouts, first_winner, second_winner
):
    """Mutation (expected, not yet run): reading the market without a lock lets both declare; the second meets
    the immutable-resolution trigger and is a 500, which the harness reports."""
    if timeouts:
        request.getfixturevalue("production_timeouts")
    w = world()
    pid = _staked(w)
    revision = close_and_finalise(w)
    results = at_market(
        monkeypatch,
        observer,
        do_declare(w["admin"], w["ref"], winner=first_winner, revision=revision),
        do_declare(w["admin"], w["ref"], winner=second_winner, revision=revision),
    )
    assert results["first"] == ("ok", ("declared", 202, False)), results
    assert results["second"][:2] == ("refused", 409) and list(results["second_errors"]) == ["state"], results
    kind = "VOID" if first_winner is None else "OUTCOME"
    assert scalar(observer, "SELECT resolution FROM predictions_market WHERE ref = %s", [w["ref"]]) == kind
    assert state_of(observer, w["ref"]) == ("VOIDED" if first_winner is None else "SETTLED")
    assert held(observer, pid) == 0
    clean(pid)


# --- Race 10: two apply runs on one market -----------------------------------------------------------------


def test_race_10_two_apply_runs_resolve_each_stake_once_with_one_bonus_each_and_no_deadlock(
    monkeypatch, observer
):
    """Mutation (expected, not yet run): removing the ACTIVE re-check lets the second run replay the keys and
    meet the stake guard trigger (a 500); no money moves twice either way."""
    w = world(people=3)
    for pid in w["people"]:
        committed(do_stake(pid, w["ref"], amount=40))
    revision = close_and_finalise(w)
    monkeypatch.setattr(settlement, "enqueue", lambda: None)  # declare only; the two runs below apply
    committed(do_declare(w["admin"], w["ref"], winner=1, revision=revision))
    assert state_of(observer, w["ref"]) == "CLOSED"
    market_id = scalar(observer, "SELECT id FROM predictions_market WHERE ref = %s", [w["ref"]])

    def run():
        return "applied", settlement.apply_market(market_id)

    results = pause_race(monkeypatch, observer, run, run, owner=settlement, name="after_participant_locked")
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    assert results["first"][1][1][1] == 0 and results["second"][1][1][1] == 0  # no failed participant
    assert state_of(observer, w["ref"]) == "SETTLED"
    for pid in w["people"]:
        assert (
            scalar(
                observer,
                BONUS_COUNT,
                [pid],
            )
            == 1
        )
        assert balance(observer, pid) == 500 + 60  # ceil(40 x 1.50)
    assert (
        scalar(
            observer,
            APPLIED_COUNT,
            [w["ref"]],
        )
        == 1
    )
    assert (
        scalar(
            observer,
            ACTIVE_COUNT,
            [w["ref"]],
        )
        == 0
    )
    clean(*w["people"])


# --- Race 11: the close job against a stake in flight ------------------------------------------------------


def test_race_11_the_close_job_skips_a_market_busy_with_a_stake_and_the_next_run_closes_it(
    monkeypatch, observer
):
    """Mutation (run, 11 December): removing `SKIP LOCKED` makes the job wait for the stake, so
    `second_blocks=False` fails: the job did not finish while the first was paused."""
    w = world()
    pid = w["people"][0]
    # Make the market due without changing anything the guard freezes (only `closes_at` may move while OPEN).
    committed(
        lambda: Market.objects.filter(ref=w["ref"]).update(closes_at=timezone.now() - timedelta(seconds=30))
    )

    def job():
        return "closed", tasks.close_due_markets()

    results = at_market(monkeypatch, observer, do_stake(pid, w["ref"]), job, second_blocks=False)
    assert results["second"] == ("ok", ("closed", 0)), results  # skipped at once: the stake holds the market
    refused(results, "first", 409, "MARKET_CLOSED", "market")  # the stake judges its own window (LG-10)
    assert state_of(observer, w["ref"]) == "OPEN"
    assert committed(tasks.close_due_markets) == 1
    assert state_of(observer, w["ref"]) == "CLOSED" and stakes_of(observer, w["ref"]) == 0
    assert engine and Account and releasers  # (module imports kept for the shared fixtures)


# --- A redemption against a stake on one balance (FR-LDG-9), both orders -----------------------------------


@pytest.mark.srs("FR-LDG-9")
@pytest.mark.parametrize("winner", ["stake", "redemption"])
def test_a_redemption_and_a_stake_against_one_balance_give_one_hold_and_one_refusal(
    monkeypatch, observer, winner
):
    """70 (stake) and 70 (redemption start) against 100: the two routes meet only at the participant's G3
    balance lock. Mutation (run, 16 December): taking the balance rows with no lock in `ledger.locks` fails
    both orders (the second is never seen waiting)."""
    w = world(funds=100)
    pid = w["people"][0]
    scene = committed(lambda: make_scene(price=70, funds=0))
    stake = do_stake(pid, w["ref"], amount=70)
    redeem = start_as(pid, scene)
    first, second = (stake, redeem) if winner == "stake" else (redeem, stake)

    results = at_balances(monkeypatch, observer, first, second)

    assert results["first"][0] == "ok", results
    assert results["second"][:3] == ("refused", 409, "INSUFFICIENT_COINS"), results
    assert held(observer, pid) == 70 and balance(observer, pid) == 100
    assert stakes_of(observer, w["ref"], pid) == (1 if winner == "stake" else 0)
    redemptions = scalar(
        observer, "SELECT count(*) FROM redemption_redemption WHERE participant_id = %s", [pid]
    )
    assert redemptions == (0 if winner == "stake" else 1)
    reserved = scalar(
        observer, "SELECT reserved FROM redemption_inventoryitem WHERE id = %s", [scene.item.pk]
    )
    assert reserved == redemptions
    assert committed(redemption_verify.problems) == []
    clean(pid)
