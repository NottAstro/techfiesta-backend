"""Admin market routes (4.10 plan sections 4, 6, 7; FR-PRD-2 to 6; AT-PRD-12, AT-PRD-13). HTTP through the
real middleware, CSRF and sessions (`tests.security.probe_urls`)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.events.models import EventState
from apps.predictions.models import Market, Outcome, Stake
from tests.predictions.helpers import (
    BASE,
    Snapshot,
    admin,
    client_for,
    close,
    finalise,
    funded,
    iso,
    make_event,
    make_staff,
    market_data,
    new_market,
    open_market,
    send,
    stake,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _post(client, body, url=BASE):
    return send(client, "POST", url, body)


@pytest.mark.srs("FR-PRD-2", "FR-PRD-3", "FR-AUD-1", scope="infrastructure")
def test_an_admin_creates_a_draft_market_with_every_field_and_it_is_audited():
    who, event = admin(), make_event()
    response = _post(client_for(who), market_data(event, multiple_outcomes=True, show_totals=True))
    assert response.status_code == 201, response.content
    body = response.json()["market"]
    assert body["state"] == "DRAFT" and body["revision"] == 1 and body["basis_version"] == 1
    assert body["id"].startswith("PM-") and body["has_stakes"] is False
    assert body["exclude_registered"] is True  # B-18 (a), SD-120 C4: prohibited by default
    assert body["multiple_outcomes"] is True and body["show_totals"] is True
    assert [(o["outcome"], o["label"], o["bonus_rate"]) for o in body["outcomes"]] == [
        (1, "Alpha", "1.50"),
        (2, "Beta", "2.00"),
    ]
    assert body["event"]["ref"] == event.ref and (body["min_stake"], body["max_stake"]) == (10, 200)
    row = AuditLog.objects.get(action="predictions.market_created")
    assert (row.actor_id, row.target_id, row.module) == (who.pk, body["id"], "predictions")
    assert row.metadata["market"] == body["id"] and row.metadata["basis_version"] == 1
    listed = client_for(who).get(BASE).json()
    assert listed["count"] == 1 and listed["results"][0]["id"] == body["id"]
    assert client_for(who).get(f"{BASE}/{body['id']}").json()["market"]["question"] == body["question"]


@pytest.mark.srs("FR-PRD-2", scope="infrastructure")
@pytest.mark.parametrize(
    ("change", "path"),
    [
        ({"outcomes": [{"label": "Only", "bonus_rate": "1.00"}]}, "outcomes"),
        (
            {"outcomes": [{"label": "A", "bonus_rate": 1.5}, {"label": "B", "bonus_rate": "1.00"}]},
            "outcomes[0].bonus_rate",
        ),
        (
            {"outcomes": [{"label": "A", "bonus_rate": "0.00"}, {"label": "B", "bonus_rate": "1.00"}]},
            "outcomes[0].bonus_rate",
        ),
        (
            {"outcomes": [{"label": "A", "bonus_rate": "100.01"}, {"label": "B", "bonus_rate": "1.00"}]},
            "outcomes[0].bonus_rate",
        ),
        (
            {"outcomes": [{"label": "A", "bonus_rate": "1.0"}, {"label": "B", "bonus_rate": "1.00"}]},
            "outcomes[0].bonus_rate",
        ),
        (
            {"outcomes": [{"label": "A", "bonus_rate": "1.00"}, {"label": "a", "bonus_rate": "1.00"}]},
            "outcomes[1].label",
        ),
        ({"min_stake": 50, "max_stake": 10}, "max_stake"),
        ({"min_stake": True}, "min_stake"),
        ({"min_stake": 0}, "min_stake"),
        ({"max_stake": 1_000_000_001}, "max_stake"),
        ({"closes_at": iso(-5)}, "closes_at"),
        ({"opens_at": "2027-01-01T10:00:00"}, "opens_at"),
        ({"question": "  "}, "question"),
        ({"question": "line\nbreak"}, "question"),
        ({"description": "x" * 2001}, "description"),
        ({"multiple_outcomes": "yes"}, "multiple_outcomes"),
        ({"event_id": 999999}, "event_id"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_a_bad_market_is_refused_with_the_field_named_and_nothing_written(change, path):
    who, event = admin(), make_event()
    before = Snapshot()
    response = _post(client_for(who), market_data(event, **change))
    assert response.status_code == 400, response.content
    assert response.json()["code"] == "VALIDATION_FAILED" and path in response.json()["errors"]
    assert before.unchanged()


@pytest.mark.srs("FR-PRD-17", scope="infrastructure")
def test_a_bonus_that_could_exceed_one_ledger_amount_is_refused_at_creation():
    who, event = admin(), make_event()
    response = _post(
        client_for(who),
        market_data(
            event,
            max_stake=1_000_000_000,
            outcomes=[{"label": "A", "bonus_rate": "1.01"}, {"label": "B", "bonus_rate": "1.00"}],
        ),
    )
    assert response.status_code == 400 and "max_stake" in response.json()["errors"]


@pytest.mark.srs("AT-PRD-13", "FR-PRD-3")
def test_at_prd_13_a_coin_manager_and_every_other_role_is_refused_on_every_admin_route():
    """Mutation (expected, not yet run): `MANAGE_PREDICTIONS` granted to the Coin Manager answers 201 here."""
    who, event = admin(), make_event()
    market = new_market(who, event, opened=False)
    clients = {}
    for role in (
        Role.COIN_MANAGER,
        Role.SIDEQUEST_MANAGER,
        Role.EVENT_COORDINATOR,
        Role.VOLUNTEER,
        Role.PARTICIPANT,
    ):
        clients[role] = client_for(make_staff(role) if role != Role.PARTICIPANT else funded())
    before = Snapshot()
    routes = [
        ("GET", BASE, None),
        ("POST", BASE, market_data(event)),
        ("GET", f"{BASE}/{market.ref}", None),
        ("PATCH", f"{BASE}/{market.ref}", {"revision": 1, "question": "Changed"}),
        ("POST", f"{BASE}/{market.ref}/open", {"revision": 1}),
        ("POST", f"{BASE}/{market.ref}/close", {"revision": 1, "reason": "x"}),
        ("POST", f"{BASE}/{market.ref}/settle", {"revision": 1, "winning_outcome": 1}),
        ("POST", f"{BASE}/{market.ref}/void", {"revision": 1, "reason": "x"}),
    ]
    for role, client in clients.items():
        for method, url, body in routes:
            response = send(client, method, url, body)
            assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN", (role, method, url)
    assert before.unchanged()
    anonymous = client_for(None)
    assert send(anonymous, "POST", BASE, market_data(event)).status_code == 401


@pytest.mark.srs("FR-PRD-5", "FR-CFG-17", scope="infrastructure")
def test_a_market_opens_only_while_its_event_is_between_published_and_live_and_not_archived():
    who = admin()
    for state in (
        EventState.DRAFT,
        EventState.RESULTS_PENDING,
        EventState.ADMIN_FINALIZED,
        EventState.SETTLED,
    ):
        event = make_event(state)
        market = new_market(who, event, opened=False)
        client = client_for(who)
        response = send(client, "POST", f"{BASE}/{market.ref}/open", {"revision": market.revision})
        assert response.status_code == 409 and "event" in response.json()["errors"], state
        assert Market.objects.get(pk=market.pk).state == "DRAFT"
    event = make_event(EventState.PUBLISHED)
    market = new_market(who, event, opened=False)
    done = send(client_for(who), "POST", f"{BASE}/{market.ref}/open", {"revision": market.revision})
    assert done.status_code == 200 and done.json()["market"]["state"] == "OPEN"
    row = AuditLog.objects.get(action="predictions.market_opened")
    assert row.new_status == "OPEN" and row.target_id == market.ref


@pytest.mark.srs("FR-PRD-5", scope="infrastructure")
def test_opening_needs_the_current_revision_and_a_closing_time_in_the_future():
    who, event = admin(), make_event()
    market = new_market(who, event, opened=False)
    client = client_for(who)
    stale = send(client, "POST", f"{BASE}/{market.ref}/open", {"revision": 7})
    assert stale.status_code == 409 and "revision" in stale.json()["errors"]
    Market.objects.filter(pk=market.pk).update(closes_at=market.opens_at + timedelta(minutes=1))
    late = send(client, "POST", f"{BASE}/{market.ref}/open", {"revision": market.revision})
    assert late.status_code == 409 and "closes_at" in late.json()["errors"]


@pytest.mark.srs("FR-PRD-2", "FR-PRD-4", scope="infrastructure")
def test_a_draft_edits_anything_and_replaces_its_outcomes_and_an_edit_needs_the_revision():
    who, event = admin(), make_event()
    market = new_market(who, event, opened=False)
    client = client_for(who)
    new_outcomes = [
        {"label": "One", "bonus_rate": "3.00"},
        {"label": "Two", "bonus_rate": "1.10"},
        {"label": "Three", "bonus_rate": "0.50"},
    ]
    response = send(
        client,
        "PATCH",
        f"{BASE}/{market.ref}",
        {"revision": 1, "question": "A new question?", "max_stake": 500, "outcomes": new_outcomes},
    )
    assert response.status_code == 200, response.content
    body = response.json()["market"]
    assert body["question"] == "A new question?" and body["max_stake"] == 500 and body["revision"] == 2
    assert [o["label"] for o in body["outcomes"]] == ["One", "Two", "Three"]
    again = send(client, "PATCH", f"{BASE}/{market.ref}", {"revision": 1, "question": "Late"})
    assert again.status_code == 409 and "revision" in again.json()["errors"]
    nothing = send(client, "PATCH", f"{BASE}/{market.ref}", {"revision": 2, "question": "A new question?"})
    assert nothing.status_code == 400
    row = AuditLog.objects.filter(action="predictions.market_updated").first()
    assert row.metadata["before"]["question"] != row.metadata["after"]["question"]


@pytest.mark.srs("FR-PRD-3", "FR-PRD-4", scope="infrastructure")
def test_an_open_market_changes_only_its_closing_time_and_until_the_first_stake_its_rates():
    who, event = admin(), make_event()
    market = new_market(who, event)
    client = client_for(who)
    frozen = send(client, "PATCH", f"{BASE}/{market.ref}", {"revision": 2, "reason": "Fix", "question": "No"})
    assert frozen.status_code == 409 and "question" in frozen.json()["errors"]
    no_reason = send(client, "PATCH", f"{BASE}/{market.ref}", {"revision": 2, "closes_at": iso(5)})
    assert no_reason.status_code == 400 and "reason" in no_reason.json()["errors"]
    later = send(
        client, "PATCH", f"{BASE}/{market.ref}", {"revision": 2, "reason": "More time", "closes_at": iso(5)}
    )
    assert later.status_code == 200 and later.json()["market"]["revision"] == 3
    past = send(client, "PATCH", f"{BASE}/{market.ref}", {"revision": 3, "reason": "x", "closes_at": iso(-1)})
    assert past.status_code == 400 and "closes_at" in past.json()["errors"]
    rates = [{"outcome": 1, "bonus_rate": "1.75"}, {"outcome": 2, "bonus_rate": "2.00"}]
    changed = send(
        client, "PATCH", f"{BASE}/{market.ref}", {"revision": 3, "reason": "Rebalance", "outcomes": rates}
    )
    assert changed.status_code == 200, changed.content
    assert changed.json()["market"]["basis_version"] == 2  # FR-PRD-16: stakes after this carry version 2


@pytest.mark.srs("AT-PRD-12", "FR-PRD-4")
def test_at_prd_12_a_rate_cannot_change_after_a_stake_and_a_stake_pays_its_snapshot():
    """Mutation (expected, not yet run): removing the 'stake exists' check lets the change reach
    `predictions_stake_outcome_fk`, which refuses it as an IntegrityError (a 500); removing the FK and the
    trigger as well (the planted part below) leaves only the snapshot, which still pays version 1's rate."""
    who, event = admin(), make_event()
    market = new_market(who, event)
    a = funded(100)
    stake(a, market, 1, 40)
    client = client_for(who)
    rates = [{"outcome": 1, "bonus_rate": "9.00"}, {"outcome": 2, "bonus_rate": "2.00"}]
    refused_change = send(
        client, "PATCH", f"{BASE}/{market.ref}", {"revision": 2, "reason": "Too late", "outcomes": rates}
    )
    assert refused_change.status_code == 409 and "outcomes" in refused_change.json()["errors"]
    assert Outcome.objects.get(market_id=market.pk, position=1).bonus_rate_x100 == 150
    # The planted precondition (SRS AT-PRD-12: "basis changed after a stake"): the owner role removes the key
    # and the trigger inside this test's transaction, and changes the rate.
    from django.db import connection

    from tests.predictions.helpers import all_immediate

    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE predictions_stake DROP CONSTRAINT predictions_stake_outcome_fk")
        cursor.execute("ALTER TABLE predictions_outcome DISABLE TRIGGER predictions_outcome_guard")
        cursor.execute(
            "UPDATE predictions_outcome SET bonus_rate_x100 = 900 WHERE market_id = %s AND position = 1",
            [market.pk],
        )
    from tests.predictions.helpers import settle

    settle(who, market, event, outcome=1)
    won = Stake.objects.get(participant_id=a.pk)
    assert won.state == "WON" and won.bonus_rate_x100 == 150 and won.bonus_amount == 60  # not 360


@pytest.mark.srs("FR-PRD-3", scope="infrastructure")
def test_a_closed_market_cannot_be_edited_and_an_admin_closes_with_a_reason():
    who, event = admin(), make_event()
    market = new_market(who, event)
    client = client_for(who)
    no_reason = send(client, "POST", f"{BASE}/{market.ref}/close", {"revision": 2})
    assert no_reason.status_code == 400 and "reason" in no_reason.json()["errors"]
    closed = send(client, "POST", f"{BASE}/{market.ref}/close", {"revision": 2, "reason": "Event moved"})
    assert closed.status_code == 200 and closed.json()["market"]["state"] == "CLOSED"
    row = AuditLog.objects.get(action="predictions.market_closed")
    assert row.reason == "Event moved" and row.actor_id == who.pk
    edit = send(client, "PATCH", f"{BASE}/{market.ref}", {"revision": 3, "reason": "x", "closes_at": iso(9)})
    assert edit.status_code == 409 and "state" in edit.json()["errors"]
    again = send(client, "POST", f"{BASE}/{market.ref}/close", {"revision": 3, "reason": "x"})
    assert again.status_code == 409 and "state" in again.json()["errors"]
    assert open_market  # (imported for the module's other tests)
    assert close and finalise  # (ditto)
