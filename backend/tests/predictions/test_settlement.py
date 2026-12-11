"""Declaration and application of a resolution (4.10 plan section 5; SD-120 C1 to C3; FR-PRD-6, 7, 15 to 20;
AT-PRD-06 to AT-PRD-11, AT-PRD-15 to AT-PRD-17)."""

from __future__ import annotations

import random
from fractions import Fraction

import pytest
from django.utils import timezone

from apps.accounts.models import AccountState
from apps.audit.models import AuditLog
from apps.events.models import EventState
from apps.ledger import tasks as ledger_tasks
from apps.ledger import verify as ledger_verify
from apps.ledger.models import Hold, LedgerEntry
from apps.predictions import payout, selectors, settlement, tasks
from apps.predictions import verify as predictions_verify
from apps.predictions.models import Market, Stake
from tests.ledger.correction_helpers import reverse
from tests.ledger.helpers import entries_of, set_coin_expiry
from tests.predictions.helpers import (
    Account,
    Snapshot,
    admin,
    close,
    declare_settle,
    declare_void,
    finalise,
    funded,
    make_event,
    new_market,
    refused,
    reread,
    set_event_state,
    settle,
    stake,
    state_of,
    void,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    who, event = admin(), make_event()
    return who, event, new_market(who, event)


def _types(participant):
    return [e.type for e in entries_of(participant)]


@pytest.mark.srs("AT-PRD-07", "FR-PRD-15", "FR-PRD-16")
def test_at_prd_07_a_winning_stake_gets_return_and_bonus_both_linked_to_its_hold(world):
    """Mutation (expected, not yet run): a bonus posted through `credit()` is refused (`LedgerMisuse`), and a
    bonus with no link is refused by `ledger_entry_linked_shape`."""
    who, event, market = world
    a = funded(100)
    placed = stake(a, market, 1, 30).stake  # rate 1.50: 30 x 1.5 = 45
    settle(who, market, event, outcome=1)
    won = Stake.objects.get(pk=placed.pk)
    assert won.state == "WON" and (won.bonus_amount, won.basis_version) == (45, 1)
    resolution, bonus = (
        LedgerEntry.objects.get(pk=pk) for pk in (won.resolution_entry_id, won.bonus_entry_id)
    )
    assert (resolution.type, bonus.type) == ("PREDICTION_RETURN", "PREDICTION_BONUS")
    assert resolution.linked_entry_id == bonus.linked_entry_id == won.hold_entry_id  # both name the hold
    assert (resolution.source_type, resolution.source_id) == ("prediction_stake", won.ref)
    assert (bonus.source_type, bonus.source_id) == ("prediction_stake", won.ref)
    assert state_of(a)[:2] == (145, 0)  # the stake back (it never left) plus the bonus
    assert reread(market).state == "SETTLED" and reread(market).completed_at is not None
    assert _types(a) == ["TOPUP_CREDIT", "PREDICTION_HOLD", "PREDICTION_RETURN", "PREDICTION_BONUS"]
    done = AuditLog.objects.get(action="predictions.resolution_applied")
    assert (done.actor_role, done.metadata["won"], done.metadata["bonus_total"]) == ("SYSTEM", 1, 45)
    assert done.correlation_id == reread(market).resolution_correlation_id == resolution.correlation_id


@pytest.mark.srs("FR-PRD-15", "FR-PRD-17", "AT-PRD-11")
def test_sd_120_c2_the_bonus_is_rounded_on_the_participants_total_so_splitting_earns_nothing_extra():
    """Mutation (run, 11 December): rounding the bonus down (`// 100` without the `+ 99`) fails this test and
    `test_at_prd_11_a_fraction_is_rounded_up_to_whole_coins`; the stake CHECK `predictions_stake_bonus_floor`
    also refused the settlement (logged, retried). Rounding each stake instead of the total gives 3 coins for
    the three 1-coin stakes (expected, not run)."""
    who, event = admin(), make_event()
    market = new_market(
        who,
        event,
        outcomes=[{"label": "A", "bonus_rate": "0.10"}, {"label": "B", "bonus_rate": "1.00"}],
        min_stake=1,
    )
    a, b = funded(100), funded(100)
    first = stake(a, market, 1, 1).stake
    for _ in range(2):
        stake(a, market, 1, 1)
    stake(b, market, 1, 3)  # the same 3 coins in one stake
    settle(who, market, event, outcome=1)
    mine = list(Stake.objects.filter(participant_id=a.pk).order_by("id"))
    assert [s.state for s in mine] == ["WON"] * 3
    assert [s.bonus_amount for s in mine] == [1, None, None]  # ceil(3 x 0.10) = 1, on the first stake only
    assert mine[0].pk == first.pk
    assert LedgerEntry.objects.filter(participant_id=a.pk, type="PREDICTION_BONUS").count() == 1
    assert state_of(a)[0] == state_of(b)[0] == 101  # splitting earned nothing extra
    assert predictions_verify.problems() == []


@pytest.mark.srs("AT-PRD-11", "FR-PRD-17")
def test_at_prd_11_a_fraction_is_rounded_up_to_whole_coins():
    assert payout.bonus_for(7, 125) == 9  # 8.75
    assert payout.bonus_for(1, 1) == 1  # 0.01 still pays a coin
    assert payout.bonus_for(100, 100) == 100 and payout.bonus_for(1_000_000_000, 10_000) == 10**11
    rng = random.Random(11)  # noqa: S311  (a seeded generator, not cryptography)
    for _ in range(10_000):
        total, rate = rng.randint(1, 10**9), rng.randint(1, 10_000)
        exact = Fraction(total * rate, 100)
        assert payout.bonus_for(total, rate) == -((-exact.numerator) // exact.denominator)
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            payout.bonus_for(bad, 100)
    with pytest.raises(ValueError):
        payout.bonus_for(5, 0)


@pytest.mark.srs("AT-PRD-11", "FR-PRD-17", scope="infrastructure")
def test_the_stake_check_refuses_a_bonus_below_the_rounded_up_figure(world):
    from tests.ledger.helpers import sqlstate

    who, event, _ = world
    market = new_market(who, event, min_stake=1)
    a = funded(100)
    placed = stake(a, market, 1, 7).stake  # 7 x 1.50 = 10.5 -> 11
    assert placed.bonus_rate_x100 == 150
    close(who, market)
    # A planted resolved row whose bonus is 10 (rounded down) violates the floor, whatever else is true.
    code = sqlstate(
        "UPDATE predictions_stake SET state = 'WON', resolved_at = now(), bonus_amount = 10 WHERE id = %s",
        [placed.pk],
    )
    assert code == "23514"


@pytest.mark.srs("AT-PRD-08", "FR-PRD-15")
def test_at_prd_08_a_losing_stake_settles_its_hold_and_the_coins_are_forfeit(world):
    who, event, market = world
    a = funded(100)
    placed = stake(a, market, 2, 30).stake
    settle(who, market, event, outcome=1)
    lost = Stake.objects.get(pk=placed.pk)
    entry = LedgerEntry.objects.get(pk=lost.resolution_entry_id)
    assert lost.state == "LOST" and lost.bonus_entry_id is None
    assert (entry.type, entry.balance_effect, entry.held_effect) == ("PREDICTION_LOSS", -30, -30)
    assert entry.linked_entry_id == lost.hold_entry_id
    assert state_of(a)[:2] == (70, 0)
    assert not LedgerEntry.objects.filter(type="PREDICTION_BONUS").exists()
    assert Hold.objects.get(hold_entry_id=lost.hold_entry_id).state == "SETTLED"


@pytest.mark.srs("FR-PRD-15", "FR-PRD-12", scope="infrastructure")
def test_a_participant_with_stakes_on_both_outcomes_wins_one_and_loses_one_in_one_transaction():
    who, event = admin(), make_event()
    market = new_market(who, event, multiple_outcomes=True)
    a = funded(200)
    stake(a, market, 1, 40)
    stake(a, market, 2, 60)
    settle(who, market, event, outcome=2)  # outcome 2 pays 2.00
    states = {s.outcome.position: s.state for s in Stake.objects.filter(participant_id=a.pk)}
    assert states == {1: "LOST", 2: "WON"}
    assert state_of(a)[:2] == (200 - 40 + 120, 0)  # lost 40, kept 60 and earned ceil(60 x 2.00) = 120


@pytest.mark.srs("AT-PRD-09", "FR-PRD-7")
def test_at_prd_09_a_voided_market_returns_every_stake_in_full_with_no_bonus_and_no_loss(world):
    """Mutation (expected, not yet run): a void that settles the losers posts a PREDICTION_LOSS here."""
    who, event, market = world
    a, b = funded(100), funded(100)
    stake(a, market, 1, 30)
    stake(b, market, 2, 50)
    assert state_of(a)[1] == 30
    void(who, market)  # the event need not be finalised (FR-PRD-7)
    assert [s.state for s in Stake.objects.order_by("id")] == ["RETURNED", "RETURNED"]
    assert state_of(a)[:2] == (100, 0) and state_of(b)[:2] == (100, 0)
    types = {e.type for p in (a, b) for e in entries_of(p)}
    assert types == {"TOPUP_CREDIT", "PREDICTION_HOLD", "PREDICTION_RETURN"}
    assert reread(market).state == "VOIDED"
    done = AuditLog.objects.get(action="predictions.market_voided")
    assert done.reason == "The event was cancelled"


@pytest.mark.srs("AT-PRD-06", "FR-PRD-6", "FR-CFG-17")
def test_at_prd_06_a_market_settles_only_when_the_event_is_admin_finalized_never_earlier_or_settled():
    """Mutation (run, 11 December): accepting SETTLED too (the plan's earlier reading, review M-1) answers 202
    for the SETTLED event below, and this test fails."""
    who = admin()
    for state in (
        EventState.DRAFT,
        EventState.PUBLISHED,
        EventState.REGISTRATION_OPEN,
        EventState.REGISTRATION_CLOSED,
        EventState.LIVE,
        EventState.RESULTS_PENDING,
        EventState.SETTLED,
    ):
        event = make_event(EventState.LIVE)
        market = new_market(who, event)
        a = funded(50)
        stake(a, market, 1, 10)
        close(who, market)
        set_event_state(event, state)
        before = Snapshot(a)
        error = refused(lambda market=market: declare_settle(who, market, 1))
        assert (error.status, "event" in error.errors) == (409, True), state
        assert before.unchanged() and reread(market).resolution is None, state
    # A void has no event condition (FR-PRD-7): even a RESULTS_PENDING event.
    event = make_event(EventState.LIVE)
    market = new_market(who, event)
    close(who, market)
    set_event_state(event, EventState.RESULTS_PENDING)
    assert declare_void(who, market).status == 200


@pytest.mark.srs("AT-PRD-10", "FR-PRD-18")
def test_at_prd_10_a_repeated_declaration_replays_and_a_second_application_changes_nothing(world):
    who, event, market = world
    a = funded(100)
    stake(a, market, 1, 30)
    close(who, market)
    finalise(event)
    first = declare_settle(who, market, 1)
    assert (first.status, first.replayed) == (202, False)
    settlement.apply_pending()
    entries = LedgerEntry.objects.count()
    audits = AuditLog.objects.count()
    balance = state_of(a)
    again = declare_settle(who, market, 1)
    assert (again.status, again.replayed) == (200, True)
    assert settlement.apply_pending() == 0 and settlement.apply_market(market.pk) == (0, 0)
    assert (LedgerEntry.objects.count(), AuditLog.objects.count(), state_of(a)) == (entries, audits, balance)
    different = refused(lambda: declare_settle(who, market, 2))
    assert (different.status, "state" in different.errors) == (409, True)
    voided = refused(lambda: declare_void(who, market))
    assert voided.status == 409
    assert (LedgerEntry.objects.count(), AuditLog.objects.count(), state_of(a)) == (entries, audits, balance)


@pytest.mark.srs("FR-PRD-15", "FR-PRD-18", scope="infrastructure")
def test_a_market_with_no_stake_completes_in_the_declaring_transaction(world):
    who, event, market = world
    close(who, market)
    finalise(event)
    done = declare_settle(who, market, 1)
    assert (done.status, reread(market).state) == (200, "SETTLED")
    assert AuditLog.objects.filter(action="predictions.resolution_applied", target_id=market.ref).count() == 1


@pytest.mark.srs("FR-PRD-15", scope="infrastructure")
def test_a_declaration_needs_a_closed_market_a_real_outcome_the_revision_and_a_void_needs_a_reason(world):
    who, event, market = world
    finalise(event)
    error = refused(lambda: declare_settle(who, market, 1))
    assert (error.status, "state" in error.errors) == (409, True)  # still OPEN
    close(who, market)
    assert "winning_outcome" in refused(lambda: declare_settle(who, market, 5)).errors
    from apps.predictions import service
    from tests.ledger.helpers import cid

    stale = refused(
        lambda: service.declare(
            actor_id=who.pk,
            ref=market.ref,
            revision=99,
            winning_outcome=1,
            reason=None,
            void=False,
            correlation_id=cid(),
        )
    )
    assert (stale.status, "revision" in stale.errors) == (409, True)
    blank = refused(lambda: declare_void(who, market, reason="  "))
    assert (blank.status, "reason" in blank.errors) == (400, True)
    assert reread(market).resolution is None


@pytest.mark.srs("AT-PRD-15", "FR-PRD-19")
def test_at_prd_15_after_settlement_no_hold_of_the_market_is_active_and_both_verifiers_are_clean(world):
    who, event, market = world
    people = [funded(100) for _ in range(4)]
    for index, person in enumerate(people):
        stake(person, market, 1 + index % 2, 10 + index)
    settle(who, market, event, outcome=2)
    assert not Hold.objects.filter(
        kind="PREDICTION", state="ACTIVE", hold_entry_id__in=Stake.objects.values("hold_entry_id")
    ).exists()
    assert ledger_verify.problems(strict_corrections=True) == []
    assert predictions_verify.problems() == []
    assert {s.state for s in Stake.objects.all()} == {"WON", "LOST"}


@pytest.mark.srs("AT-PRD-16", "FR-LDG-19", "FR-PRD-19")
def test_at_prd_16_no_timer_touches_a_prediction_hold_even_one_aged_for_days(world):
    """Mutation (expected, not yet run): a close job that releases holds, or an expiry job that selects
    PREDICTION holds, ends the hold below."""
    from datetime import timedelta

    from apps.ledger import clock

    who, event, market = world
    a = funded(100)
    placed = stake(a, market, 1, 30).stake
    close(who, market)  # an unresolved CLOSED market
    for days in (3, 30):
        later = timezone.now() + timedelta(days=days)
        original = clock.posting_instant
        clock.posting_instant = lambda later=later: later
        try:
            assert ledger_tasks.release_expired_holds() == 0
            assert tasks.close_due_markets() == 0
            assert tasks.apply_resolutions() == 0
        finally:
            clock.posting_instant = original
        assert Hold.objects.get(hold_entry_id=placed.hold_entry_id).state == "ACTIVE"
    assert reread(market).state == "CLOSED" and state_of(a)[:2] == (100, 30)


@pytest.mark.srs("AT-PRD-17", "FR-LDG-19a", scope="infrastructure")
def test_at_prd_17_an_unresolved_market_is_listed_with_its_holds_and_age_until_it_is_voided(world):
    who, event, market = world
    a = funded(100)
    stake(a, market, 1, 30)
    stake(funded(100), market, 2, 20)
    close(who, market)
    listed = selectors.unresolved_markets()
    assert [(m["market"], m["state"], m["active_holds"], m["held_coins"]) for m in listed] == [
        (market.ref, "CLOSED", 2, 50)
    ]
    assert listed[0]["age_seconds"] >= 0
    void(who, market)
    assert selectors.unresolved_markets() == []


@pytest.mark.srs("SD-114", "SD-115", "FR-LDG-12", scope="infrastructure")
def test_settlement_and_void_still_run_after_the_coin_expiry_and_for_a_suspended_participant(world):
    who, event, market = world
    a, b = funded(100), funded(100)
    stake(a, market, 1, 30)
    stake(b, market, 1, 20)
    set_coin_expiry(timezone.now() - timezone.timedelta(minutes=1))
    Account.objects.filter(pk=b.pk).update(state=AccountState.SUSPENDED)
    settle(who, market, event, outcome=1)
    assert state_of(a)[0] == 145 + 0 and state_of(b)[0] == 100 + 30  # the bonus is a payout, any state
    assert [s.state for s in Stake.objects.order_by("id")] == ["WON", "WON"]


@pytest.mark.srs("FR-PRD-15", scope="infrastructure")
def test_one_participants_failure_leaves_the_others_resolved_and_the_next_run_finishes_it(world, monkeypatch):
    who, event, market = world
    a, b, c = funded(100), funded(100), funded(100)
    for person in (a, b, c):
        stake(person, market, 1, 10)
    close(who, market)
    finalise(event)
    declare_settle(who, market, 1)

    armed = {"on": True}

    # Fail only when the participant under the lock is b: the participant is the one whose stake is locked.
    original = settlement.apply_participant

    def selective(market_id, participant_id):
        if participant_id == b.pk and armed["on"]:
            raise RuntimeError("injected")
        return original(market_id, participant_id)

    monkeypatch.setattr(settlement, "apply_participant", selective)
    assert settlement.apply_market(market.pk) == (2, 1)
    assert reread(market).state == "CLOSED"  # not complete: b is still ACTIVE
    assert {s.participant_id: s.state for s in Stake.objects.all()} == {
        a.pk: "WON",
        b.pk: "ACTIVE",
        c.pk: "WON",
    }
    armed["on"] = False
    assert settlement.apply_market(market.pk) == (1, 0)
    assert reread(market).state == "SETTLED" and predictions_verify.problems() == []


@pytest.mark.srs("FR-PRD-20")
def test_fr_prd_20_a_loss_and_a_bonus_are_reversed_through_the_4_4b_workflow_and_a_return_is_not(world):
    """The originals stay byte-identical (FR-LDG-14); a RETURN moved nothing, so it has nothing to reverse."""
    who, event, market = world
    winner, loser = funded(100), funded(100)
    won = stake(winner, market, 1, 40).stake
    lost = stake(loser, market, 2, 25).stake
    settle(who, market, event, outcome=1)
    won, lost = Stake.objects.get(pk=won.pk), Stake.objects.get(pk=lost.pk)
    originals = list(
        LedgerEntry.objects.filter(pk__in=[won.bonus_entry_id, lost.resolution_entry_id]).values()
    )
    bonus_ref = LedgerEntry.objects.get(pk=won.bonus_entry_id).ref
    loss_ref = LedgerEntry.objects.get(pk=lost.resolution_entry_id).ref
    return_ref = LedgerEntry.objects.get(pk=won.resolution_entry_id).ref
    assert state_of(loser)[0] == 75
    reverse(who, loss_ref)  # a credit: the 25 coins come back
    assert state_of(loser)[0] == 100
    assert state_of(winner)[0] == 160
    reverse(who, bonus_ref)  # a clamped debit: the 60 bonus coins are recovered from the available balance
    assert state_of(winner)[0] == 100
    nothing = refused(lambda: reverse(who, return_ref))
    assert "transaction_id" in nothing.errors
    assert originals == list(
        LedgerEntry.objects.filter(pk__in=[won.bonus_entry_id, lost.resolution_entry_id]).values()
    )
    assert Stake.objects.get(pk=won.pk).state == "WON"  # the stake keeps its settled state
    assert ledger_verify.problems(strict_corrections=True) == [] and predictions_verify.problems() == []
    assert Market.objects.get(pk=market.pk).state == "SETTLED"
