# ruff: noqa: S101, E501  (test assertions)
"""Unfinalisation (plan 4.6f RF-9, RF-11; T-7, T-8; FR-REG-43, FR-LDG-18, FR-LDG-17).

The reversal itself is 4.6d1's `corrections.reverse_linked`. Until that branch is merged the fixture
`with_reverse_linked` installs a double of it (`reverse_linked_double.py`); the tests then prove this module's side
of the contract: what it calls, what it records, what it refuses."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.events.models import RegisterableEvent
from apps.ledger import corrections, verify
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType
from apps.predictions import settlement
from apps.results import seams
from apps.results.models import EventFinalisation, FinalisationAward
from tests.ledger.helpers import Actor, cid, make_staff, posting, src
from tests.predictions.helpers import declare_settle, new_market
from tests.results.helpers import (
    audit_rows,
    balance_of,
    client_for,
    confirmed_in,
    coordinator_of,
    entries,
    finalise,
    live_event,
    make_account,
    settle,
    submit,
    unfinalise,
    unsettle,
)

pytestmark = pytest.mark.django_db


def _admin():
    return client_for(make_account(Role.ADMIN))


def _problem(response, status=409, code="VALIDATION_FAILED") -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    return body


def _finalised(reward: int = 30, n: int = 2):
    event = live_event(winner_coin_reward=reward)
    people = [confirmed_in(event) for _ in range(n)]
    client = _admin()
    assert submit(client, event, [r for _, r in people]).status_code == 201
    assert finalise(client, event).status_code == 200
    return event, people, client


def _event(event) -> RegisterableEvent:
    return RegisterableEvent.objects.get(pk=event.pk)


@pytest.mark.srs("FR-REG-43", "FR-LDG-17", scope="infrastructure")
def test_unfinalising_reverses_each_award_by_one_linked_applied_request_and_ledger_verify_passes(
    with_reverse_linked,
):
    event, people, client = _finalised()
    winner = people[0][0]
    (award_entry,) = entries(winner, "WINNER_REWARD")
    response = unfinalise(client, event, "The wrong winner was entered")
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["event"]["state"] == "RESULTS_PENDING" and body["finalisation"]["reversed"] is True
    assert body["reversals"] == [
        {"position": 1, "amount": 30, "recovered": 30, "shortfall": 0, "already_reversed": False}
    ]
    assert body["shortfall_total"] == 0 and body["settled_markets"] == []
    assert balance_of(winner) == 0
    (reversal,) = entries(winner, "REVERSAL")
    assert reversal.linked_entry_id == award_entry.pk
    request = ReversalRequest.objects.get(target_entry_id=award_entry.pk)
    assert (
        request.state == "APPLIED"
        and request.applied_entry_id == reversal.pk
        and request.approval_required is False
    )
    assert request.request_key == f"unfin-{EventFinalisation.objects.get().ref}-{winner.pk}"
    fin = EventFinalisation.objects.get()
    assert fin.reversed_at is not None and fin.reversed_by.role == Role.ADMIN
    assert fin.reversal_reason == "The wrong winner was entered" and fin.reversal_correlation_id is not None
    assert FinalisationAward.objects.get().reversal_entry_id == reversal.pk
    moved = audit_rows(AuditAction.EVENT_STATE_CHANGED, event).order_by("-id").first()
    assert (moved.previous_status, moved.new_status, moved.metadata["cause"]) == (
        "ADMIN_FINALIZED",
        "RESULTS_PENDING",
        "finalisation_reversed",
    )
    row = audit_rows(AuditAction.RESULTS_FINALISATION_REVERSED, event).get()
    assert (
        row.metadata == {"reversed": 1, "shortfall_total": 0, "settled_markets": []}
        and row.reason == "The wrong winner was entered"
    )
    assert verify.problems(strict_corrections=True) == []


@pytest.mark.srs("FR-LDG-18", scope="infrastructure")
def test_a_spent_award_reverses_with_a_shortfall_and_the_balance_never_goes_negative(with_reverse_linked):
    event, people, client = _finalised()
    winner = people[0][0]
    with posting([winner], Actor.participant(winner.pk)) as session:
        session.debit(
            participant=winner.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=25,
            source=src(),
            correlation_id=cid(),
        )
    assert balance_of(winner) == 5
    body = unfinalise(client, event).json()
    assert (
        body["reversals"][0]["recovered"] == 5
        and body["reversals"][0]["shortfall"] == 25
        and body["shortfall_total"] == 25
    )
    assert balance_of(winner) == 0
    assert (
        audit_rows(AuditAction.RESULTS_FINALISATION_REVERSED, event).get().metadata["shortfall_total"] == 25
    )
    assert verify.problems(strict_corrections=True) == []


@pytest.mark.srs("FR-REG-43", scope="infrastructure")
def test_a_new_finalisation_after_a_reversal_has_a_new_ref_and_pays_again(with_reverse_linked):
    event, people, client = _finalised()
    winner = people[0][0]
    first = EventFinalisation.objects.get()
    assert unfinalise(client, event).status_code == 200
    again = finalise(client, event)
    assert again.status_code == 200 and again.json()["replayed"] is False
    second = EventFinalisation.objects.exclude(pk=first.pk).get()
    assert second.ref != first.ref and second.reversed_at is None
    assert balance_of(winner) == 30
    keys = set(entries(winner, "WINNER_REWARD").values_list("idempotency_key", flat=True))
    assert keys == {
        f"WINNER_REWARD:event_finalisation:{first.ref}:{winner.pk}",
        f"WINNER_REWARD:event_finalisation:{second.ref}:{winner.pk}",
    }
    assert verify.problems(strict_corrections=True) == []


def test_the_reason_is_required_and_only_an_admin_may_unfinalise(with_reverse_linked):
    event, _people, client = _finalised()
    for bad in (None, "", "  "):
        body = {} if bad is None else {"reason": bad}
        assert (
            client.generic(
                "POST",
                f"/api/admin/events/{event.pk}/unfinalize",
                __import__("json").dumps(body),
                "application/json",
                HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
            ).status_code
            == 400
        )
    for account in (coordinator_of(event), make_account(Role.VOLUNTEER), make_account(Role.COIN_MANAGER)):
        assert unfinalise(client_for(account), event).status_code == 403
    assert _event(event).state == "ADMIN_FINALIZED" and EventFinalisation.objects.get().reversed_at is None


def test_a_state_other_than_admin_finalized_is_409_and_settled_must_be_unsettled_first(with_reverse_linked):
    event, _people, client = _finalised()
    RegisterableEvent.objects.filter(pk=event.pk).update(state="SETTLED")
    body = _problem(unfinalise(client, event))
    assert body["reason"] == "EVENT_SETTLED" and EventFinalisation.objects.get().reversed_at is None
    live = live_event()
    assert _problem(unfinalise(client, live))["reason"] == "EVENT_STATE"


@pytest.mark.srs("FR-REG-43", scope="infrastructure")
def test_an_award_already_reversed_by_an_applied_correction_is_a_replay(with_reverse_linked):
    event, people, client = _finalised()
    winner = people[0][0]
    (award_entry,) = entries(winner, "WINNER_REWARD")
    admin = make_staff(Role.ADMIN)
    outcome = corrections.request_reversal(
        actor_id=admin.pk,
        transaction_id=award_entry.ref,
        reason="Corrected by hand",
        request_key="manual-fix-0001",
        correlation_id=cid(),
    )
    assert outcome.status == 201
    response = unfinalise(client, event)
    assert response.status_code == 200, response.content
    assert response.json()["reversals"][0]["already_reversed"] is True
    assert entries(winner, "REVERSAL").count() == 1  # no second reversal
    assert FinalisationAward.objects.get().reversal_entry_id == entries(winner, "REVERSAL").get().pk
    assert _event(event).state == "RESULTS_PENDING"


@pytest.mark.srs("FR-LDG-17", scope="infrastructure")
def test_a_pending_reversal_request_refuses_the_whole_unfinalisation(with_reverse_linked):
    event, people, client = _finalised()
    winner = people[0][0]
    (award_entry,) = entries(winner, "WINNER_REWARD")
    manager = make_staff(Role.COIN_MANAGER)
    outcome = corrections.request_reversal(
        actor_id=manager.pk,
        transaction_id=award_entry.ref,
        reason="Looks wrong",
        request_key="manager-ask-0001",
        correlation_id=cid(),
    )
    assert outcome.status == 202
    body = _problem(unfinalise(client, event))
    assert body["reason"] == "REVERSAL_PENDING" and "finalisation" in body["errors"]
    assert _event(event).state == "ADMIN_FINALIZED" and EventFinalisation.objects.get().reversed_at is None
    assert entries(winner, "REVERSAL").count() == 0 and balance_of(winner) == 30
    assert FinalisationAward.objects.get().reversal_entry_id is None
    assert not audit_rows(AuditAction.RESULTS_FINALISATION_REVERSED, event).exists()


@pytest.mark.skipif(seams.available(), reason="4.6d1's reverse_linked is present: the seam is open")
def test_without_the_reversal_function_the_unfinalisation_is_refused_and_writes_nothing():
    event, people, client = _finalised()
    body = _problem(unfinalise(client, event))
    assert body["reason"] == "REVERSAL_UNAVAILABLE"
    assert _event(event).state == "ADMIN_FINALIZED" and balance_of(people[0][0]) == 30
    assert EventFinalisation.objects.get().reversed_at is None


def test_a_zero_reward_finalisation_unfinalises_with_no_reversal(settled):
    event, people, client = _finalised(reward=0)
    response = unfinalise(client, event)
    assert response.status_code == 200 and response.json()["reversals"] == []
    assert (
        _event(event).state == "RESULTS_PENDING" and LedgerEntry.objects.filter(type="REVERSAL").count() == 0
    )
    assert EventFinalisation.objects.get().reversed_at is not None


@pytest.mark.srs("FR-PRD-6", "FR-PRD-20", scope="infrastructure")
def test_a_settled_market_stands_after_the_reversal_and_is_listed(with_reverse_linked):
    event = live_event()
    people = [confirmed_in(event) for _ in range(2)]
    admin_account = make_staff(Role.ADMIN)
    market = new_market(admin_account, event)
    client = _admin()
    assert submit(client, event, [r for _, r in people]).status_code == 201
    assert finalise(client, event).status_code == 200
    declare_settle(admin_account, market, 1)
    settlement.apply_pending()
    body = unfinalise(client, event).json()
    assert body["settled_markets"] == [market.ref]
    market.refresh_from_db()
    assert market.state == "SETTLED"
    assert audit_rows(AuditAction.RESULTS_FINALISATION_REVERSED, event).get().metadata["settled_markets"] == [
        market.ref
    ]


def test_each_finalisation_has_its_own_request_keys(with_reverse_linked):
    event, people, client = _finalised()
    first = EventFinalisation.objects.get().ref
    assert unfinalise(client, event).status_code == 200
    assert finalise(client, event).status_code == 200
    assert unfinalise(client, event).status_code == 200
    keys = set(ReversalRequest.objects.values_list("request_key", flat=True))
    assert len(keys) == 2 and any(first in k for k in keys)


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_a_backward_move_runs_no_provider_and_no_hook(with_reverse_linked):
    """RF-3: providers and hooks run on a FORWARD move only. Mutation caught: hooks on a backward move."""
    from apps.events import blockers, transition_hooks

    event, _people, client = _finalised()
    calls = []

    def hook(e):
        calls.append(("hook", e.state))

    def provider(e):
        calls.append(("provider", e.state))
        return []

    for state in ("RESULTS_PENDING", "ADMIN_FINALIZED"):
        transition_hooks.register(state, hook)
        blockers.register(state, provider)
    try:
        assert unfinalise(client, event).status_code == 200  # ADMIN_FINALIZED -> RESULTS_PENDING: backward
        assert calls == []
        assert (
            finalise(client, event).status_code == 200
        )  # forward: the ADMIN_FINALIZED set runs and the hook
        assert calls == [("provider", "RESULTS_PENDING"), ("hook", "RESULTS_PENDING")]
        calls.clear()
        assert (
            settle(client, event).status_code == 200
        )  # forward into SETTLED: the ADMIN_FINALIZED set is re-run
        assert ("provider", "ADMIN_FINALIZED") in calls
        calls.clear()
        assert unsettle(client, event).status_code == 200  # SETTLED -> ADMIN_FINALIZED: backward
        assert calls == []
    finally:
        for state in ("RESULTS_PENDING", "ADMIN_FINALIZED"):
            transition_hooks.unregister(state, hook)
            blockers.unregister(state, provider)
