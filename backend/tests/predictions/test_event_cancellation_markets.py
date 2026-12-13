# ruff: noqa: E501  (long lines in docstrings and test data)
"""The event-cancellation marker voids prediction markets (slice 4.6d1 CP-1; plan 4.6d RL-3, section 5.2, RL-22;
ED-10; FR-PRD-7: "the event was cancelled").

Inside the marker's own transaction every OPEN market of the event is closed and every unresolved OPEN or CLOSED
one is declared VOID by the cancelling Admin; the stakes go back in full through the existing settlement job
(AT-PRD-09 through this path). Nothing can open a market afterwards."""

from __future__ import annotations

import pytest

from apps.audit.models import AuditLog
from apps.events import cancellation
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry
from apps.predictions import settlement
from apps.predictions import verify as predictions_verify
from apps.predictions.models import Market, Stake
from tests.ledger.helpers import cid, state_of
from tests.predictions.helpers import (
    admin,
    close,
    funded,
    make_event,
    market_data,
    new_market,
    open_market,
    refused,
    reread,
    stake,
)

pytestmark = pytest.mark.django_db


def _cancel(who, event, reason="The venue is unavailable."):
    return cancellation.cancel_event(
        event.pk,
        {"reason": reason, "confirm": event.slug, "expected_version": event.version},
        actor=who,
        correlation_id=cid(),
    )


@pytest.mark.srs("FR-PRD-7", "AT-PRD-09", scope="infrastructure")
def test_an_open_and_a_closed_market_are_voided_and_every_stake_comes_back_in_full():
    who, event = admin(), make_event()
    open_one, closed_one = new_market(who, event), new_market(who, event)
    closed_one = close(who, closed_one)
    alice, bob = funded(1000), funded(1000)
    stake(alice, open_one, outcome=1, amount=60)
    stake(bob, open_one, outcome=2, amount=40)
    before = {p.pk: state_of(p) for p in (alice, bob)}
    assert before[alice.pk][1] == 60 and before[bob.pk][1] == 40  # the stakes are held

    outcome = _cancel(who, event)
    assert outcome.replayed is False
    voided = [reread(m) for m in (open_one, closed_one)]
    assert {m.resolution for m in voided} == {"VOID"} and {m.resolved_by_id for m in voided} == {who.pk}
    assert all("The event was cancelled: The venue is unavailable." == m.resolution_reason for m in voided)
    assert reread(closed_one).state == "VOIDED"  # no stake: completed in the transaction
    assert reread(open_one).state == "CLOSED"  # a stake is active until the settlement job returns it

    assert settlement.apply_pending() >= 1
    assert reread(open_one).state == "VOIDED"
    assert {s.state for s in Stake.objects.filter(market=open_one)} == {"RETURNED"}
    assert state_of(alice)[:2] == (1000, 0) and state_of(bob)[:2] == (1000, 0)
    assert LedgerEntry.objects.filter(type="PREDICTION_RETURN").count() == 2
    assert ledger_verify.problems(strict_corrections=True) == [] and predictions_verify.problems() == []


def test_the_marker_audits_the_close_and_the_void_under_one_correlation_id():
    who, event = admin(), make_event()
    market = new_market(who, event)
    _cancel(who, event)
    marker = AuditLog.objects.get(action="config.event_cancelled", event_ref=event.ref)
    rows = AuditLog.objects.filter(correlation_id=marker.correlation_id).order_by("id")
    actions = [r.action for r in rows]
    # the settlement step that completes a market with no stake is SYSTEM's own row, between close and void
    assert actions[0] == "predictions.market_closed" and actions[-1] == "config.event_cancelled"
    assert {"predictions.market_voided", "predictions.resolution_applied"} == set(actions[1:-1])
    closed = rows[0]
    voided = next(r for r in rows if r.action == "predictions.market_voided")
    assert closed.actor_id == voided.actor_id == who.pk and closed.reason == "The venue is unavailable."
    assert voided.reason.startswith("The event was cancelled:") and voided.event_ref == event.ref
    assert marker.metadata["markets_voided"] == 1 and market.pk


def test_a_draft_market_is_left_alone_and_can_never_open():
    who, event = admin(), make_event()
    draft = new_market(who, event, opened=False)
    _cancel(who, event)
    assert reread(draft).state == "DRAFT" and reread(draft).resolution is None
    refused_open = refused(lambda: open_market(who, draft))
    assert refused_open.errors["event"] == "This event has been cancelled."
    assert reread(draft).state == "DRAFT"


def test_a_market_cannot_be_created_for_a_cancelled_event():
    from apps.predictions import service

    who, event = admin(), make_event()
    _cancel(who, event)
    error = refused(
        lambda: service.create_market(actor_id=who.pk, data=market_data(event), correlation_id=cid())
    )
    assert error.status == 409 and error.errors["event"] == "This event has been cancelled."
    assert Market.objects.count() == 0


def test_a_market_already_voided_or_settled_is_not_touched_again():
    who, event = admin(), make_event()
    done = new_market(who, event)
    from tests.predictions.helpers import void

    void(who, done)
    audits = AuditLog.objects.filter(action__startswith="predictions.").count()
    _cancel(who, event)
    assert AuditLog.objects.filter(action__startswith="predictions.").count() == audits
    assert reread(done).state == "VOIDED"


def test_the_replay_voids_nothing_a_second_time():
    who, event = admin(), make_event()
    new_market(who, event)
    first = _cancel(who, event)
    again = cancellation.cancel_event(
        event.pk,
        {"reason": "The venue is unavailable.", "confirm": event.slug, "expected_version": event.version + 1},
        actor=who,
        correlation_id=cid(),
    )
    assert first.replayed is False and again.replayed is True
    assert AuditLog.objects.filter(action="predictions.market_voided").count() == 1


def test_the_dry_run_counts_open_closed_voided_markets_and_active_stakes():
    who, event = admin(), make_event()
    a, b, c = new_market(who, event), new_market(who, event), new_market(who, event)
    stake(funded(), a, amount=30)
    close(who, b)
    from tests.predictions.helpers import void

    void(who, c)
    counts = cancellation.cancel_event(event.pk, {"dry_run": True}, actor=who, correlation_id=cid()).counts
    assert counts["markets"] == {"open": 1, "closed": 1, "voided": 1, "active_stakes": 1}
    assert reread(a).state == "OPEN"
