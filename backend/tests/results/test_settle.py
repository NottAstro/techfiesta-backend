# ruff: noqa: S101, E501  (test assertions)
"""Settlement, unsettlement, the ED-11 blockers and the posting guard (plan 4.6f RF-12, RF-13; T-8, T-10; ED-11,
FR-CFG-16, FR-CFG-17, FR-PRD-6, SD-120 C3)."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError
from apps.events import blockers as event_blockers
from apps.events.models import RegisterableEvent
from apps.ledger import corrections, sources
from apps.ledger.models import Hold, LedgerEntry
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.predictions import settlement
from apps.predictions.models import Market
from apps.results import blockers as result_blockers
from apps.results import resolvers
from apps.results.models import EventFinalisation
from tests.ledger.helpers import cid, credit, make_participant, make_staff
from tests.predictions.helpers import declare_settle, new_market, stake
from tests.registrations.helpers import planted
from tests.results.helpers import (
    audit_rows,
    client_for,
    confirmed_in,
    coordinator_of,
    entries,
    finalise,
    live_event,
    make_account,
    plant,
    settle,
    submit,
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


def _finalised(n: int = 2, **columns):
    event = live_event(**columns)
    people = [confirmed_in(event) for _ in range(n)]
    client = _admin()
    assert submit(client, event, [r for _, r in people]).status_code == 201
    assert finalise(client, event).status_code == 200
    return event, people, client


def _state(event) -> str:
    return RegisterableEvent.objects.get(pk=event.pk).state


def _kinds(response) -> list[str]:
    return [b["kind"] for b in response.json().get("blockers", [])]


@pytest.mark.srs("FR-CFG-16", "ED-11", scope="infrastructure")
def test_settle_and_unsettle_need_an_admin_and_a_reason_and_a_clean_event():
    event, _people, client = _finalised()
    for account in (coordinator_of(event), make_account(Role.VOLUNTEER), make_account(Role.COIN_MANAGER)):
        assert settle(client_for(account), event).status_code == 403
    for bad in ("", "  "):
        assert settle(client, event, reason=bad).status_code == 400
    assert _state(event) == "ADMIN_FINALIZED"
    done = settle(client, event, "Everything is reconciled")
    assert done.status_code == 200 and done.json()["event"]["state"] == "SETTLED"
    row = audit_rows(AuditAction.EVENT_STATE_CHANGED, event).order_by("-id").first()
    assert (row.previous_status, row.new_status, row.reason, row.metadata["cause"]) == (
        "ADMIN_FINALIZED",
        "SETTLED",
        "Everything is reconciled",
        "settled",
    )
    assert _problem(settle(client, event))["reason"] == "EVENT_STATE"  # a repeat is 409 with the state
    assert unsettle(client_for(coordinator_of(event)), event).status_code == 403
    assert unsettle(client, event, reason="").status_code == 400
    back = unsettle(client, event, "A correction is needed")
    assert back.status_code == 200 and _state(event) == "ADMIN_FINALIZED"
    assert (
        audit_rows(AuditAction.EVENT_STATE_CHANGED, event).order_by("-id").first().metadata["cause"]
        == "unsettled"
    )
    assert _problem(unsettle(client, event))["reason"] == "EVENT_STATE"
    assert settle(client, event).status_code == 200


def test_only_an_admin_finalized_event_settles():
    event = live_event()
    client = _admin()
    assert _problem(settle(client, event))["reason"] == "EVENT_STATE"
    assert submit(client, event, [confirmed_in(event)[1]]).status_code == 201
    assert _problem(settle(client, event))["reason"] == "EVENT_STATE"


@pytest.mark.srs("ED-11", scope="infrastructure")
def test_an_unresolved_market_blocks_the_settlement_and_a_settled_one_does_not():
    event = live_event()
    people = [confirmed_in(event) for _ in range(2)]
    admin = make_staff(Role.ADMIN)
    market = new_market(admin, event)
    client = _admin()
    assert submit(client, event, [r for _, r in people]).status_code == 201
    assert finalise(client, event).status_code == 200
    refused = settle(client, event)
    assert _problem(refused, 400)["reason"] == "BLOCKED" and _kinds(refused) == [
        "predictions.unresolved_markets"
    ]
    assert _state(event) == "ADMIN_FINALIZED"
    listed = client.get(f"/api/admin/events/{event.pk}/blockers?target=SETTLED").json()
    assert [b["kind"] for b in listed["blockers"]] == ["predictions.unresolved_markets"]
    declare_settle(admin, market, 1)
    settlement.apply_pending()
    assert Market.objects.get(pk=market.pk).state == "SETTLED"
    assert settle(client, event).status_code == 200
    assert client.get(f"/api/admin/events/{event.pk}/blockers?target=SETTLED").json()["blockers"] == []


def test_a_winner_award_that_disagrees_with_the_ledger_blocks():
    event, _people, client = _finalised(winner_coin_reward=30)
    plant("UPDATE results_finalisationaward SET share = 29")
    refused = settle(client, event)
    assert (
        _kinds(refused) == ["results.winner_rewards_incomplete"]
        and _problem(refused, 400)["reason"] == "BLOCKED"
    )
    assert _state(event) == "ADMIN_FINALIZED"


def test_winner_rewards_incomplete_catches_correlation_key_solo_share_and_reversal_mismatches():
    # Solo share differing from finalisation reward (even when entry amount matches share)
    e1, _p1, c1 = _finalised(winner_coin_reward=30)
    plant(("UPDATE results_eventfinalisation SET reward = 99 WHERE event_id = %s", [e1.pk]))
    assert _kinds(settle(c1, e1)) == ["results.winner_rewards_incomplete"]

    # Entry correlation_id mismatch
    e2, _p2, c2 = _finalised(winner_coin_reward=30)
    plant(
        (
            "UPDATE results_eventfinalisation SET correlation_id = gen_random_uuid() WHERE event_id = %s",
            [e2.pk],
        )
    )
    assert _kinds(settle(c2, e2)) == ["results.winner_rewards_incomplete"]

    # Entry idempotency_key mismatch
    e3, p3, c3 = _finalised(winner_coin_reward=30)
    (award3,) = entries(p3[0][0], "WINNER_REWARD")
    plant(
        (
            "UPDATE ledger_ledgerentry SET idempotency_key = 'WINNER_REWARD:event_finalisation:FN-WRONG000:1' "
            "WHERE id = %s",
            [award3.pk],
        ),
        tables=("ledger_ledgerentry",),
    )
    assert _kinds(settle(c3, e3)) == ["results.winner_rewards_incomplete"]

    # Premature reversal_entry_id on a live finalisation, and non-REVERSAL on a reversed one
    e4, p4, c4 = _finalised(winner_coin_reward=30)
    (award4,) = entries(p4[0][0], "WINNER_REWARD")
    other_entry = credit(p4[0][0], 5, EntryType.TOPUP_CREDIT)
    plant(
        (
            "UPDATE results_finalisationaward SET reversal_entry_id = %s WHERE entry_id = %s",
            [other_entry.id, award4.pk],
        )
    )
    assert _kinds(settle(c4, e4)) == ["results.winner_rewards_incomplete"]
    plant(
        (
            "UPDATE results_eventfinalisation SET reversed_at = statement_timestamp(), "
            "reversed_by_id = finalised_by_id, reversal_reason = 'x', reversal_correlation_id = correlation_id "
            "WHERE event_id = %s",
            [e4.pk],
        )
    )
    assert result_blockers.winner_rewards_incomplete(e4)[0].kind == "results.winner_rewards_incomplete"


def test_an_admin_finalized_event_with_no_live_finalisation_cannot_settle():
    event = live_event()
    RegisterableEvent.objects.filter(pk=event.pk).update(state="ADMIN_FINALIZED")
    refused = settle(_admin(), event)
    assert _kinds(refused) == ["results.winner_rewards_incomplete"]
    assert refused.json()["blockers"][0]["refs"] == ["no live finalisation"]


def test_a_confirmed_registration_with_base_coins_and_no_entry_blocks_and_one_with_its_entry_does_not():
    event, people, client = _finalised()
    missing = people[1][1]
    planted([("UPDATE registrations_registration SET base_coins_awarded = 10 WHERE id = %s", [missing.pk])])
    refused = settle(client, event)
    assert _kinds(refused) == ["results.base_coins_missing"] and refused.json()["blockers"][0]["refs"] == [
        missing.ref
    ]
    credit(people[1][0], 10, EntryType.REGISTRATION_REWARD, Source("registration", missing.ref))
    assert settle(client, event).status_code == 200


def test_an_active_stake_hold_blocks_the_settlement_only():
    event = live_event()
    people = [confirmed_in(event) for _ in range(2)]
    admin = make_staff(Role.ADMIN)
    market = new_market(admin, event)
    gambler = make_participant()  # the market excludes registered participants
    credit(gambler, 100)
    stake(gambler, market, 1, 30)
    (hold,) = Hold.objects.filter(participant_id=gambler.pk)
    found = result_blockers.event_holds_active(event)
    assert [b.kind for b in found] == ["results.event_holds_active"] and found[0].refs == (hold.ref,)
    # Registered for SETTLED only: ADMIN_FINALIZED must never be blocked by a staked market (events/blockers.py).
    assert result_blockers.event_holds_active not in event_blockers._PROVIDERS.get("ADMIN_FINALIZED", [])
    assert result_blockers.event_holds_active in event_blockers._PROVIDERS["SETTLED"]
    client = _admin()
    assert submit(client, event, [r for _, r in people]).status_code == 201
    assert finalise(client, event).status_code == 200  # a staked market never blocks finalising


@pytest.mark.srs("ED-11", scope="infrastructure")
def test_a_pending_reversal_and_a_pending_adjustment_request_on_the_events_entries_block():
    event, people, client = _finalised()
    winner = people[0][0]
    (award,) = entries(winner, "WINNER_REWARD")
    manager = make_staff(Role.COIN_MANAGER)
    outcome = corrections.request_reversal(
        actor_id=manager.pk,
        transaction_id=award.ref,
        reason="Check this",
        request_key="ask-reversal-1",
        correlation_id=cid(),
    )
    assert outcome.status == 202
    refused = settle(client, event)
    assert _kinds(refused) == ["results.pending_event_corrections"] and refused.json()["blockers"][0][
        "refs"
    ] == [outcome.request.ref]
    corrections.cancel(
        actor_id=manager.pk,
        table=corrections.Kind.REVERSAL,
        ref=outcome.request.ref,
        reason="Mistake",
        correlation_id=cid(),
    )
    assert settle(client, event).status_code == 200
    assert unsettle(client, event).status_code == 200
    adjustment = corrections.request_adjustment(
        actor_id=manager.pk,
        unique_user_id=winner.unique_user_id,
        kind="ADJUSTMENT",
        amount=5,
        reason="Fix",
        direction="CREDIT",
        linked_transaction_id=award.ref,
        request_key="ask-adjust-01",
        correlation_id=cid(),
    )
    assert adjustment.status == 202
    refused = settle(client, event)
    assert _kinds(refused) == ["results.pending_event_corrections"] and refused.json()["blockers"][0][
        "refs"
    ] == [adjustment.request.ref]


def test_a_blocker_provider_from_another_slice_is_re_run_at_settle_and_a_fault_is_500():
    event, _people, client = _finalised()
    probe = lambda e: [event_blockers.Blocker("probe.flag", 1, "A flag is unresolved.", ("F-1",))]  # noqa: E731
    event_blockers.register("ADMIN_FINALIZED", probe)  # the FR-CFG-17 set (4.6d, 4.8c) is re-run at settle
    try:
        refused = settle(client, event)
        assert _kinds(refused) == ["probe.flag"] and _state(event) == "ADMIN_FINALIZED"
    finally:
        event_blockers.unregister("ADMIN_FINALIZED", probe)

    def broken(_event):
        raise RuntimeError("fault")

    event_blockers.register("SETTLED", broken)
    try:
        assert settle(client, event).status_code == 500
    finally:
        event_blockers.unregister("SETTLED", broken)
    assert _state(event) == "ADMIN_FINALIZED"


# --- the posting guard (RF-13) ---------------------------------------------------------------------------------


@pytest.mark.srs("ED-11", scope="infrastructure")
def test_after_settled_a_correction_of_the_events_entries_is_409_until_it_is_unsettled():
    event, people, client = _finalised()
    winner = people[0][0]
    (award,) = entries(winner, "WINNER_REWARD")
    base = credit(people[1][0], 10, EntryType.REGISTRATION_REWARD, Source("registration", people[1][1].ref))
    assert settle(client, event).status_code == 200
    admin = make_staff(Role.ADMIN)
    for entry in (award, base):
        with pytest.raises(ApiError) as raised:
            corrections.request_reversal(
                actor_id=admin.pk,
                transaction_id=entry.ref,
                reason="Late fix",
                request_key=f"late-fix-{entry.ref}",
                correlation_id=cid(),
            )
        assert (
            raised.value.status == 409
            and raised.value.extra["reason"] == "EVENT_SETTLED"
            and "event" in raised.value.errors
        )
    with pytest.raises(ApiError) as raised:
        corrections.request_adjustment(
            actor_id=admin.pk,
            unique_user_id=winner.unique_user_id,
            kind="ADJUSTMENT",
            amount=5,
            reason="Fix",
            direction="CREDIT",
            linked_transaction_id=award.ref,
            request_key="late-adjust-1",
            correlation_id=cid(),
        )
    assert raised.value.status == 409
    assert not LedgerEntry.objects.filter(type="REVERSAL").exists()
    # A correction that names no event entry is untouched, and unsettling reopens the event's entries.
    plain = corrections.request_adjustment(
        actor_id=admin.pk,
        unique_user_id=winner.unique_user_id,
        kind="MANUAL_CREDIT",
        amount=5,
        reason="Goodwill",
        direction=None,
        linked_transaction_id=None,
        request_key="plain-credit-1",
        correlation_id=cid(),
    )
    assert plain.status == 201
    assert unsettle(client, event).status_code == 200
    assert (
        corrections.request_reversal(
            actor_id=admin.pk,
            transaction_id=award.ref,
            reason="Now allowed",
            request_key="reopened-fix-1",
            correlation_id=cid(),
        ).status
        == 201
    )


def test_a_request_that_waited_cannot_be_approved_after_settled():
    event, people, client = _finalised()
    (award,) = entries(people[0][0], "WINNER_REWARD")
    manager = make_staff(Role.COIN_MANAGER)
    outcome = corrections.request_reversal(
        actor_id=manager.pk,
        transaction_id=award.ref,
        reason="Check",
        request_key="wait-approve-1",
        correlation_id=cid(),
    )
    RegisterableEvent.objects.filter(pk=event.pk).update(
        state="SETTLED"
    )  # a direct plant: settle itself would refuse
    admin = make_staff(Role.ADMIN)
    with pytest.raises(ApiError) as raised:
        corrections.approve(
            actor_id=admin.pk,
            table=corrections.Kind.REVERSAL,
            ref=outcome.request.ref,
            note=None,
            correlation_id=cid(),
        )
    assert raised.value.status == 409 and raised.value.extra["reason"] == "EVENT_SETTLED"
    assert not LedgerEntry.objects.filter(type="REVERSAL").exists()


def test_the_event_resolvers_name_the_event_of_each_source_and_agree_with_the_bulk_sql():
    event = live_event()
    people = [confirmed_in(event) for _ in range(2)]
    other = live_event()
    _, other_reg = confirmed_in(other)
    admin = make_staff(Role.ADMIN)
    market = new_market(admin, event)  # a market opens only before the event leaves LIVE
    gambler = make_participant()
    credit(gambler, 100)
    stake_row = stake(gambler, market, 1, 30)
    client = _admin()
    assert submit(client, event, [r for _, r in people]).status_code == 201
    assert finalise(client, event).status_code == 200
    fn = EventFinalisation.objects.get()
    assert sources.resolve_event("registration", people[0][1].ref) == event.pk
    assert sources.resolve_event("registration", other_reg.ref) == other.pk
    assert sources.resolve_event("event_finalisation", fn.ref) == event.pk
    assert sources.resolve_event("prediction_stake", stake_row.stake.ref) == event.pk
    assert (
        sources.resolve_event("registration", "RG-NOPE") is None
        and sources.resolve_event("hold", "HD-1") is None
    )
    base = credit(people[1][0], 10, EntryType.REGISTRATION_REWARD, Source("registration", people[1][1].ref))
    foreign = credit(people[1][0], 10, EntryType.REGISTRATION_REWARD, Source("registration", other_reg.ref))
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT e.id FROM ledger_ledgerentry e WHERE {resolvers.ENTRY_OF_EVENT_SQL} ORDER BY e.id",  # noqa: S608
            {"event": event.pk},
        )
        ids = [row[0] for row in cursor.fetchall()]
    assert base.id in ids and foreign.id not in ids
    assert entries(people[0][0], "WINNER_REWARD").get().pk in ids
    assert set(resolvers.SOURCE_TYPES) == set(resolvers.RESOLVERS)
