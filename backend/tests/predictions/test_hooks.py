"""The lifecycle hooks of slice 4.10 (SD-120 C3; FR-PRD-5; FR-CFG-17 contract, 4.3 plan section 5.5)."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.audit.models import AuditLog
from apps.events import blockers, transition_hooks
from apps.events.models import EventState
from apps.predictions import hooks
from tests.events.helpers import admin_client
from tests.predictions.helpers import (
    Snapshot,
    admin,
    close,
    funded,
    make_event,
    new_market,
    reread,
    set_event_state,
    settle,
    stake,
    void,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-CFG-17", "FR-PRD-5", scope="infrastructure")
def test_the_provider_and_the_hook_are_registered_by_the_app():
    assert hooks.unresolved_markets_blocker in blockers._PROVIDERS["SETTLED"]
    assert hooks.close_open_markets in transition_hooks.registered("RESULTS_PENDING")
    # 4.3's `predictions.active_holds` is withdrawn (F-2): no PREDICTIONS provider for these targets.
    # Deliberate change (4.6d1 RL-23): the REGISTRATIONS app registers its two held-row providers there
    # (FR-CFG-17). Deliberate change (4.6f RF-21): `results.open_orders` is registered for RESULTS_PENDING.
    for target in ("ADMIN_FINALIZED", "RESULTS_PENDING"):
        assert not [
            p for p in blockers._PROVIDERS.get(target, []) if p.__module__.startswith("apps.predictions")
        ]


@pytest.mark.srs("FR-CFG-17", "AT-PRD-17", scope="infrastructure")
def test_an_unresolved_market_blocks_settled_and_a_resolved_one_does_not():
    who, event = admin(), make_event(EventState.ADMIN_FINALIZED)
    live = make_event()
    market = new_market(who, live)
    a = funded(100)
    stake(a, market, 1, 10)
    found = blockers.blockers_for(live, "SETTLED")
    # Deliberate change (4.6f, RF-12): a staked market also holds coins, so `results.event_holds_active`
    # joins `predictions.unresolved_markets` on SETTLED until the market settles and releases the hold.
    pred = [b for b in found if b.kind == "predictions.unresolved_markets"]
    assert [(b.kind, b.count, b.refs, b.link) for b in pred] == [
        (
            "predictions.unresolved_markets",
            1,
            (market.ref,),
            f"/predictions?event={live.pk}&unresolved=true",
        )
    ]
    assert {b.kind for b in found} == {"predictions.unresolved_markets", "results.event_holds_active"}
    assert market.ref not in pred[0].message and "participant" not in pred[0].message
    # Through the real endpoint, as an Admin.
    body = admin_client().get(f"/api/admin/events/{live.pk}/blockers?target=SETTLED").json()
    assert {b["kind"] for b in body["blockers"]} == {
        "predictions.unresolved_markets",
        "results.event_holds_active",
    }
    close(who, market)
    assert blockers.blockers_for(live, "SETTLED")  # CLOSED is still unresolved
    settle(who, market, live, outcome=1)
    assert blockers.blockers_for(live, "SETTLED") == []
    assert [b for b in blockers.blockers_for(event, "SETTLED") if b.kind.startswith("predictions.")] == []


@pytest.mark.srs("FR-CFG-17", scope="infrastructure")
def test_the_provider_contract_read_only_bounded_and_fail_closed(monkeypatch):
    who, event = admin(), make_event()
    new_market(who, event, opened=False)  # a DRAFT holds no coins and blocks nothing
    for _ in range(52):
        new_market(who, event)
    before = Snapshot()
    with CaptureQueriesContext(connection) as queries:
        found = blockers.blockers_for(event, "SETTLED")
    assert all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries)  # no write
    assert not any(" FOR " in q["sql"].upper() for q in queries)  # no lock
    assert before.unchanged()
    assert found[0].count == 52 and len(found[0].refs) == blockers.MAX_REFS == 50  # bounded, the count true
    # Fail closed: any exception in the provider refuses the move.
    monkeypatch.setattr(hooks, "Market", None)
    with pytest.raises(blockers.BlockerProviderError):
        blockers.blockers_for(event, "SETTLED")


@pytest.mark.srs("FR-PRD-5", "FR-PRD-18", scope="infrastructure")
def test_the_results_pending_hook_closes_every_open_market_of_the_event_in_the_callers_transaction():
    """Held (4.6f calls it from the transition, which does not exist yet): proven by calling it directly, in a
    transaction, as the transition will."""
    who, event = admin(), make_event()
    other = make_event()
    open_one, open_two = new_market(who, event), new_market(who, event)
    draft = new_market(who, event, opened=False)
    elsewhere = new_market(who, other)
    done = new_market(who, event)
    close(who, done)
    a = funded(100)
    stake(a, open_one, 1, 10)
    set_event_state(event, EventState.RESULTS_PENDING)
    assert hooks.close_open_markets(event) == 2
    assert [reread(m).state for m in (open_one, open_two, done, draft, elsewhere)] == [
        "CLOSED",
        "CLOSED",
        "CLOSED",
        "DRAFT",
        "OPEN",
    ]
    row = AuditLog.objects.get(action="predictions.market_closed", target_id=open_one.ref)
    assert (row.actor_role, row.metadata["cause"]) == ("SYSTEM", "event")
    assert reread(open_one).closed_by_id is None
    assert hooks.close_open_markets(event) == 0
    transition_hooks.run(event, "RESULTS_PENDING")  # the registry runs the same hook
    void(who, open_one)
    assert reread(open_one).state == "VOIDED"
