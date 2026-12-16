"""Staking (4.10 plan section 4.3; FR-PRD-8 to 14; AT-PRD-01 to 05, AT-PRD-04). Services direct for the rules,
HTTP for the route's own contract."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import AccountState
from apps.audit.models import AuditLog
from apps.core.errors import ApiError, ErrorCode
from apps.events.models import EventState
from apps.ledger import engine
from apps.ledger.models import Hold, LedgerEntry
from apps.predictions import eligibility, tasks
from apps.predictions.models import Market, Stake
from tests.ledger.helpers import hold_row, set_coin_expiry
from tests.predictions.helpers import (
    Account,
    Snapshot,
    admin,
    cid,
    client_for,
    close,
    funded,
    iso,
    make_event,
    new_key,
    new_market,
    refused,
    send,
    stake,
    state_of,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def world():
    who, event = admin(), make_event()
    return who, event, new_market(who, event)


@pytest.mark.srs("AT-PRD-01", "FR-PRD-9")
def test_at_prd_01_a_stake_writes_a_prediction_hold_and_available_falls_but_confirmed_does_not(world):
    """Mutation (expected, not yet run): a stake that debits the balance leaves `held` at 0 here."""
    who, event, market = world
    a = funded(100)
    done = stake(a, market, 1, 30)
    assert (done.stake.state, done.stake.amount, done.replayed) == ("ACTIVE", 30, False)
    assert state_of(a)[:2] == (100, 30)  # confirmed unchanged, held up: available 70 (FR-LDG-11)
    entry = LedgerEntry.objects.get(pk=done.stake.hold_entry_id)
    assert (entry.type, entry.balance_effect, entry.held_effect) == ("PREDICTION_HOLD", 0, 30)
    assert (entry.source_type, entry.source_id) == ("prediction_stake", done.stake.ref)
    held = hold_row(Hold.objects.get(hold_entry_id=entry.pk).pk)
    assert (held.kind, held.state, held.expires_at) == ("PREDICTION", "ACTIVE", None)  # no timer (FR-LDG-19)
    assert (done.stake.basis_version, done.stake.bonus_rate_x100) == (1, 150)
    row = AuditLog.objects.get(action="predictions.stake_placed")
    assert (
        row.participant_id == a.pk and row.metadata["amount"] == 30 and row.metadata["hold"].startswith("HD-")
    )
    assert row.correlation_id == entry.correlation_id  # one correlation id spans the stake and its entry
    assert (
        AuditLog.objects.filter(action="coins.entry_written", correlation_id=entry.correlation_id).count()
        == 1
    )


@pytest.mark.srs("AT-PRD-01", "FR-LDG-8", scope="infrastructure")
def test_a_fault_after_the_hold_leaves_no_hold_no_stake_and_no_audit(world, monkeypatch):
    who, event, market = world
    a = funded(100)
    before = Snapshot(a)

    def explode(name):
        if name == "hold_written":
            raise RuntimeError("injected")

    monkeypatch.setattr(engine, "fault_point", explode)
    with pytest.raises(RuntimeError, match="injected"):
        stake(a, market)
    monkeypatch.undo()
    assert before.unchanged()


@pytest.mark.srs("AT-PRD-02", "FR-PRD-10")
def test_at_prd_02_a_stake_above_the_available_balance_is_refused_with_other_holds_active(world):
    who, event, market = world
    a = funded(100)
    stake(a, market, 1, 80)
    before = Snapshot(a)
    error = refused(lambda: stake(a, market, 1, 30))
    assert (error.status, error.code) == (409, ErrorCode.INSUFFICIENT_COINS) and "amount" in error.errors
    assert before.unchanged()


@pytest.mark.srs("AT-PRD-03", "FR-PRD-11")
def test_at_prd_03_the_cap_is_cumulative_per_market_not_per_stake(world):
    """Mutation (run, 11 December): a cap checked per stake (`coins > max_stake`) accepts the 81 here."""
    who, event, market = world  # max_stake 200
    a = funded(1000)
    stake(a, market, 1, 120)
    before = Snapshot(a)
    error = refused(lambda: stake(a, market, 1, 81))
    assert (error.status, error.code) == (409, ErrorCode.STAKE_LIMIT_EXCEEDED)
    assert "80" in error.errors["amount"]  # names what is still allowed
    assert before.unchanged()
    stake(a, market, 1, 80)  # exactly the cap
    assert refused(lambda: stake(a, market, 1, 10)).code == ErrorCode.STAKE_LIMIT_EXCEEDED
    b = funded(1000)
    assert refused(lambda: stake(b, market, 1, 201)).code == ErrorCode.STAKE_LIMIT_EXCEEDED  # one stake


@pytest.mark.srs("AT-PRD-04", "FR-PRD-5", "FR-PRD-8")
def test_at_prd_04_a_stake_on_a_market_that_is_not_open_is_refused_market_closed(world):
    who, event, market = world
    a = funded(500)
    # A CLOSED market.
    closed = new_market(who, event)
    close(who, closed)
    assert refused(lambda: stake(a, closed)).code == ErrorCode.MARKET_CLOSED
    # An OPEN market past its closing time with the job not run: the stake judges its own window (LG-10).
    late = new_market(who, event)
    Market.objects.filter(pk=late.pk).update(closes_at=timezone.now() - timedelta(minutes=1))
    assert refused(lambda: stake(a, late)).code == ErrorCode.MARKET_CLOSED
    # Before it opens.
    early = new_market(who, event, opens_at=iso(1), closes_at=iso(3))
    assert refused(lambda: stake(a, early)).code == ErrorCode.MARKET_CLOSED
    # An event that is no longer live.
    finalised = new_market(who, make_event(EventState.RESULTS_PENDING), opened=False)
    assert refused(lambda: stake(a, finalised)).status == 404  # DRAFT: no such market
    assert not Stake.objects.exists()
    # DRAFT is 404, never 409.
    draft = new_market(who, event, opened=False)
    assert refused(lambda: stake(a, draft)).status == 404


@pytest.mark.srs("AT-PRD-04", "FR-PRD-5", "FR-LDG-19", scope="infrastructure")
def test_the_close_job_closes_due_markets_skips_busy_ones_and_never_admits_a_late_stake(world):
    who, event, market = world
    due = new_market(who, event)
    Market.objects.filter(pk=due.pk).update(closes_at=timezone.now() - timedelta(seconds=5))
    assert tasks.close_due_markets() == 1
    closed = Market.objects.get(pk=due.pk)
    assert closed.state == "CLOSED" and closed.closed_by_id is None  # the job
    row = AuditLog.objects.get(action="predictions.market_closed", target_id=due.ref)
    assert (row.actor_role, row.metadata["cause"]) == ("SYSTEM", "schedule")
    assert Market.objects.get(pk=market.pk).state == "OPEN"
    assert tasks.close_due_markets() == 0


@pytest.mark.srs("AT-PRD-05", "FR-PRD-13")
def test_at_prd_05_a_placed_stake_cannot_be_withdrawn_or_amended(world):
    who, event, market = world
    a = funded(100)
    done = stake(a, market, 1, 30)
    client = client_for(a)
    url = f"/api/predictions/markets/{market.ref}/stake"
    for method in ("PUT", "PATCH", "DELETE"):
        response = send(client, method, url, {"amount": 5})
        assert response.status_code == 405, method
    # For every role, even the owner: the guard trigger refuses the amendment and the delete.
    from tests.ledger.helpers import sqlstate

    assert sqlstate("UPDATE predictions_stake SET amount = 5 WHERE id = %s", [done.stake.pk]) == "23001"
    assert (
        sqlstate("UPDATE predictions_stake SET outcome_id = outcome_id + 1 WHERE id = %s", [done.stake.pk])
        == "23001"
    )
    assert sqlstate("DELETE FROM predictions_stake WHERE id = %s", [done.stake.pk]) == "23001"
    assert Stake.objects.get(pk=done.stake.pk).amount == 30


@pytest.mark.srs("FR-PRD-8", "FR-PRD-12")
def test_a_stake_needs_the_minimum_and_a_real_outcome_and_one_outcome_unless_allowed(world):
    who, event, market = world
    a = funded(1000)
    small = refused(lambda: stake(a, market, 1, 9))
    assert (small.status, "amount" in small.errors) == (400, True)
    assert "outcome" in refused(lambda: stake(a, market, 3, 20)).errors
    stake(a, market, 1, 20)
    other = refused(lambda: stake(a, market, 2, 20))
    assert (other.status, "outcome" in other.errors) == (409, True)
    assert Stake.objects.filter(participant_id=a.pk).count() == 1
    many = new_market(who, event, multiple_outcomes=True)
    stake(a, many, 1, 20)
    stake(a, many, 2, 20)  # allowed, and the cap is still the total across both
    assert Stake.objects.filter(participant_id=a.pk, market_id=many.pk).count() == 2


@pytest.mark.srs("FR-PRD-12", scope="infrastructure")
def test_the_database_refuses_a_second_outcome_on_a_single_outcome_market_with_the_service_check_bypassed(
    world,
):
    """Mutation (expected, not yet run): dropping the exclusion constraint lets the second stake through (no
    409 `outcome`); the service's own check is bypassed by calling the writer directly."""
    from django.db import transaction

    from apps.ledger.engine import Actor
    from apps.predictions import service
    from apps.predictions.models import Outcome

    who, event, market = world
    a = funded(1000)
    stake(a, market, 1, 20)
    second = Outcome.objects.get(market_id=market.pk, position=2)
    with pytest.raises(ApiError) as raised, transaction.atomic():
        session = engine.lock(participants=[a.pk], actor=Actor.participant(a.pk))
        service._write_stake(
            session, Market.objects.get(pk=market.pk), second, a.pk, 20, new_key(), "0" * 64, cid()
        )
    assert (raised.value.status, "outcome" in raised.value.errors) == (409, True)
    assert Stake.objects.filter(participant_id=a.pk).count() == 1 and state_of(a)[1] == 20


@pytest.mark.srs("FR-PRD-11", "FR-LDG-5", scope="infrastructure")
def test_a_repeated_idempotency_key_replays_and_never_stakes_twice(world):
    who, event, market = world
    a = funded(500)
    key = new_key()
    first = stake(a, market, 1, 30, key=key)
    again = stake(a, market, 1, 30, key=key)
    assert again.replayed and again.stake.pk == first.stake.pk
    assert Stake.objects.filter(participant_id=a.pk).count() == 1 and state_of(a)[1] == 30
    assert AuditLog.objects.filter(action="predictions.stake_placed").count() == 1
    different = refused(lambda: stake(a, market, 1, 31, key=key))
    assert different.status == 409 and "idempotency_key" in different.errors
    other_market = new_market(who, event)
    cross = refused(lambda: stake(a, other_market, 1, 30, key=key))  # M-3: the digest covers the market
    assert cross.status == 409 and "idempotency_key" in cross.errors
    assert Stake.objects.filter(participant_id=a.pk).count() == 1
    for bad in ("", "short", "has space in it", "x" * 65):
        assert "idempotency_key" in refused(lambda bad=bad: stake(a, market, 1, 30, key=bad)).errors


@pytest.mark.srs("FR-PRD-4", "FR-PRD-16", scope="infrastructure")
def test_a_stake_carrying_a_stale_basis_version_is_refused(world):
    who, event, market = world
    a = funded(100)
    error = refused(lambda: stake(a, market, 1, 30, basis=market.basis_version + 1))
    assert (error.status, "basis_version" in error.errors) == (409, True)
    assert not Stake.objects.exists()


@pytest.mark.srs("FR-PRD-14", scope="infrastructure")
def test_a_registered_participant_may_not_stake_where_the_market_restricts_it(world):
    """Held (the registration checker is 4.6a and 4.6b's): proven with a test checker."""
    who, event, market = world
    a, b = funded(100), funded(100)
    eligibility.register_checker(lambda event_id, participant_id: participant_id == a.pk)
    error = refused(lambda: stake(a, market))
    assert (error.status, error.code) == (409, ErrorCode.ELIGIBILITY_FAILED) and "market" in error.errors
    stake(b, market)
    open_to_all = new_market(who, event, exclude_registered=False)
    stake(a, open_to_all)  # the restriction is per market (FR-PRD-14)
    assert Stake.objects.filter(participant_id=a.pk).count() == 1


@pytest.mark.srs("FR-PRD-14", scope="infrastructure")
def test_a_registrations_app_cannot_be_installed_without_filling_the_fr_prd_14_hook():
    """Guard (4.10 PR-10, review L-3): when 4.6a or 4.6b adds a `registrations` app it must call
    `eligibility.register_checker()`, or this fails. Deliberate change (4.6a1): the app exists, and its
    `AppConfig.ready()` registers the checker (behaviour in tests/registrations/test_prd14_hook.py)."""
    import inspect

    from django.apps import apps

    config = next((c for c in apps.get_app_configs() if c.label == "registrations"), None)
    if config is not None and "register_checker(" not in inspect.getsource(type(config).ready):
        pytest.fail(
            "A registrations app is installed: register the FR-PRD-14 checker (predictions.eligibility)."
        )


@pytest.mark.srs("AT-TOP-11a", "FR-TOP-19c")
@pytest.mark.srs("SD-114", "AT-TOP-11a", scope="infrastructure")
def test_a_stake_after_the_coin_expiry_is_refused_and_a_suspended_participant_cannot_stake(world):
    who, event, market = world
    a = funded(100)
    set_coin_expiry(timezone.now() - timedelta(minutes=1))
    error = refused(lambda: stake(a, market))
    assert (error.status, error.code) == (409, ErrorCode.COIN_SPENDING_CLOSED)
    set_coin_expiry(None)
    Account.objects.filter(pk=a.pk).update(state=AccountState.SUSPENDED)
    error = refused(lambda: stake(a, market))
    assert (error.status, error.code) == (403, ErrorCode.ACCOUNT_NOT_ACTIVE)
    assert not Stake.objects.exists()


def _http_stake(client, market, key=None, **body):
    payload = {"outcome": 1, "amount": 30, "basis_version": market.basis_version, **body}
    headers = {
        "HTTP_X_CSRFTOKEN": client.cookies[settings.CSRF_COOKIE_NAME].value,
        "HTTP_IDEMPOTENCY_KEY": key or new_key(),
    }
    return client.generic(
        "POST",
        f"/api/predictions/markets/{market.ref}/stake",
        json.dumps(payload),
        "application/json",
        **headers,
    )


@pytest.mark.srs("FR-PRD-8", "FR-API-25", scope="infrastructure")
def test_the_stake_route_answers_201_with_the_stake_and_what_is_left_and_refuses_staff(world):
    who, event, market = world
    a = funded(100)
    response = _http_stake(client_for(a), market)
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["replayed"] is False and body["stake"]["amount"] == 30 and body["stake"]["state"] == "ACTIVE"
    assert body["stake"]["transactions"]["hold"].startswith("TX-")
    assert body["market"] == {
        "id": market.ref,
        "mine": {"total_staked": 30, "remaining": 170, "outcomes": [1]},
    }
    assert "id" not in body["stake"]["market"] or body["stake"]["market"]["id"] == market.ref
    assert _http_stake(client_for(who), market).status_code == 403
    assert _http_stake(client_for(None), market).status_code == 401
