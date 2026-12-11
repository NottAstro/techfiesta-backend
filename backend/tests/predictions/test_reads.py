"""Participant reads and visibility (4.10 plan PR-17; FR-PRD-21, 22; AT-PRD-14)."""

from __future__ import annotations

import pytest

from apps.events.models import EventState
from apps.predictions import eligibility
from apps.predictions.models import Stake
from tests.predictions.helpers import (
    admin,
    client_for,
    close,
    funded,
    iso,
    make_event,
    new_market,
    settle,
    stake,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

MARKETS = "/api/predictions/markets"
MINE = "/api/predictions/mine"
MARKET_KEYS = {
    "id",
    "event",
    "question",
    "description",
    "outcomes",
    "min_stake",
    "max_stake",
    "opens_at",
    "closes_at",
    "multiple_outcomes",
    "basis_version",
    "mine",
}
STAKE_KEYS = {
    "id",
    "market",
    "outcome",
    "outcome_label",
    "amount",
    "bonus_rate",
    "basis_version",
    "state",
    "placed_at",
    "resolved_at",
    "result",
    "transactions",
}


@pytest.mark.srs("AT-PRD-14", "FR-PRD-22")
def test_at_prd_14_a_participant_sees_their_own_stakes_and_no_one_elses_and_totals_only_when_set():
    """Mutation (expected, not yet run): totals shown while `show_totals` is off give a number, not null."""
    who, event = admin(), make_event()
    market = new_market(who, event)
    shown = new_market(who, event, show_totals=True)
    a, b = funded(500), funded(500)
    stake(a, market, 1, 30)
    stake(b, market, 2, 90)
    stake(b, shown, 1, 70)
    body = client_for(a).get(MARKETS).json()
    assert body["count"] == 2
    rows = {row["id"]: row for row in body["results"]}
    assert set(rows[market.ref]) == MARKET_KEYS
    assert rows[market.ref]["mine"] == {"total_staked": 30, "remaining": 170, "outcomes": [1]}
    assert [o["total_staked"] for o in rows[market.ref]["outcomes"]] == [None, None]  # show_totals is off
    assert [o["total_staked"] for o in rows[shown.ref]["outcomes"]] == [70, 0]  # only an aggregate
    assert rows[shown.ref]["mine"] == {"total_staked": 0, "remaining": 200, "outcomes": []}
    assert rows[market.ref]["event"] == {"id": event.ref, "title": event.title}
    mine = client_for(a).get(MINE).json()
    assert mine["count"] == 1 and set(mine["results"][0]) == STAKE_KEYS
    assert mine["results"][0]["amount"] == 30 and mine["results"][0]["market"]["id"] == market.ref
    # b's stake is nowhere. Structural checks (integration fix, 11 December): the earlier substring test also
    # matched digits inside timestamps, so it failed at random.
    b_refs = set(Stake.objects.filter(participant_id=b.pk).values_list("ref", flat=True))
    assert len(b_refs) == 2 and not b_refs & {r["id"] for r in mine["results"]}
    assert all(r["amount"] != 90 for r in mine["results"])

    def keys(node):
        if isinstance(node, dict):
            for k, v in node.items():
                yield k
                yield from keys(v)
        elif isinstance(node, list):
            for v in node:
                yield from keys(v)

    assert not [k for k in keys([body, mine]) if "participant" in k or "account" in k]
    assert not any(ref in str(body) + str(mine) for ref in b_refs)
    assert client_for(b).get(MINE).json()["count"] == 2


@pytest.mark.srs("FR-PRD-21", scope="infrastructure")
def test_the_market_list_hides_what_is_not_open_not_yet_open_or_not_live_or_restricted():
    who = admin()
    event = make_event()
    visible = new_market(who, event)
    draft = new_market(who, event, opened=False)
    closed = new_market(who, event)
    close(who, closed)
    future = new_market(who, event, opens_at=iso(1), closes_at=iso(3))  # opens in an hour
    ended = new_market(who, make_event())
    from apps.events.models import RegisterableEvent

    RegisterableEvent.objects.filter(pk=ended.event_id).update(state=EventState.RESULTS_PENDING)
    restricted = new_market(who, event)
    a = funded(10)
    eligibility.register_checker(lambda event_id, participant_id: True)
    unrestricted = new_market(who, event, exclude_registered=False)
    ids = [row["id"] for row in client_for(a).get(MARKETS).json()["results"]]
    assert unrestricted.ref in ids and visible.ref not in ids and restricted.ref not in ids
    assert not {draft.ref, closed.ref, future.ref, ended.ref} & set(ids)
    eligibility.clear_checker()
    ids = [row["id"] for row in client_for(a).get(MARKETS).json()["results"]]
    assert {visible.ref, restricted.ref, unrestricted.ref} <= set(ids)
    assert not {draft.ref, closed.ref, future.ref, ended.ref} & set(ids)


@pytest.mark.srs("FR-PRD-21", scope="infrastructure")
def test_mine_filters_active_and_settled_and_shows_the_result_and_transaction_ids():
    who, event = admin(), make_event()
    done, live = new_market(who, event), new_market(who, event)
    a = funded(300)
    stake(a, done, 1, 40)
    stake(a, live, 1, 20)
    settle(who, done, event, outcome=1)
    client = client_for(a)
    active = client.get(f"{MINE}?state=active").json()
    settled = client.get(f"{MINE}?state=settled").json()
    assert [r["state"] for r in active["results"]] == ["ACTIVE"]
    assert [r["state"] for r in settled["results"]] == ["WON"]
    won = settled["results"][0]
    assert won["result"] == {"returned": 40, "bonus": 60, "lost": 0}
    assert all(won["transactions"][k].startswith("TX-") for k in ("hold", "resolution", "bonus"))
    assert active["results"][0]["transactions"]["resolution"] is None
    assert client.get(f"{MINE}?state=all").json()["count"] == 2
    assert client.get(f"{MINE}?state=bogus").status_code == 400
    assert client.get(f"{MINE}?page=9").status_code == 404
    assert client_for(who).get(MINE).status_code == 403  # only a participant has stakes
    assert client_for(None).get(MARKETS).status_code == 401
