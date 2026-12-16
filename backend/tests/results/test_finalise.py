# ruff: noqa: S101, E501  (test assertions)
"""Finalisation of a solo event (plan 4.6f RF-7, RF-8, RF-14; T-4 to T-6; FR-REG-40, FR-DATA-18, SD-115, FR-CFG-17)."""

from __future__ import annotations

import pytest

from apps.accounts.models import AccountState, Role
from apps.audit.actions import AuditAction
from apps.events import blockers
from apps.events.models import RegisterableEvent
from apps.ledger.models import LedgerEntry
from apps.results.models import EventFinalisation, FinalisationAward
from tests.registrations.helpers import planted
from tests.results.helpers import (
    Account,
    audit_rows,
    balance_of,
    client_for,
    confirmed_in,
    coordinator_of,
    entries,
    finalise,
    live_event,
    make_account,
    post,
    submit,
    url,
)

pytestmark = pytest.mark.django_db


def _admin():
    return client_for(make_account(Role.ADMIN))


def _problem(response, status=409, code="VALIDATION_FAILED") -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    return body


def _pending(reward: int = 30, n: int = 3):
    """A RESULTS_PENDING event with `n` placed entrants (first place first) and its Admin client."""
    event = live_event(winner_coin_reward=reward)
    people = [confirmed_in(event) for _ in range(n)]
    client = _admin()
    assert submit(client, event, [r for _, r in people]).status_code == 201
    return event, people, client


def _event(event) -> RegisterableEvent:
    return RegisterableEvent.objects.get(pk=event.pk)


@pytest.mark.srs("FR-REG-40")
@pytest.mark.srs("FR-REG-40", "FR-DATA-18", scope="infrastructure")
def test_first_place_gets_the_reward_others_nothing_and_the_posting_is_pinned():
    event, people, client = _pending()
    response = finalise(client, event)
    assert response.status_code == 200, response.content
    body = response.json()
    assert (
        body["replayed"] is False
        and body["total_issued"] == 30
        and body["event"]["state"] == "ADMIN_FINALIZED"
    )
    winner, runner, third = (p for p, _ in people)
    assert (balance_of(winner), balance_of(runner), balance_of(third)) == (30, 0, 0)
    fin = EventFinalisation.objects.get(event_id=event.pk)
    (entry,) = entries(winner, "WINNER_REWARD")
    assert (entry.amount, entry.source_type, entry.source_id) == (30, "event_finalisation", fin.ref)
    assert entry.idempotency_key == f"WINNER_REWARD:event_finalisation:{fin.ref}:{winner.pk}"
    assert (
        entry.actor_type == "STAFF"
        and entry.actor.role == Role.ADMIN
        and str(entry.correlation_id) == str(fin.correlation_id)
    )
    assert (fin.reward, fin.event_config_version, fin.rewarded_positions) == (30, event.config_version, "1")
    assert fin.reversed_at is None and fin.reason == "Results checked"
    awards = FinalisationAward.objects.filter(finalisation=fin)
    assert [(a.position, a.share, a.team_size) for a in awards] == [
        (1, 30, 1)
    ] and awards.get().entry_id == entry.pk
    assert LedgerEntry.objects.filter(type="WINNER_REWARD").count() == 1
    moved = audit_rows(AuditAction.EVENT_STATE_CHANGED, event).order_by("-id").first()
    assert (moved.previous_status, moved.new_status, moved.metadata["cause"]) == (
        "RESULTS_PENDING",
        "ADMIN_FINALIZED",
        "finalised",
    )
    row = audit_rows(AuditAction.RESULTS_FINALISED, event).get()
    assert row.metadata == {
        "revision": 1,
        "reward": 30,
        "recipients": 1,
        "total_issued": 30,
        "config_version": event.config_version,
    }


def test_a_later_change_of_the_reward_does_not_change_the_award():
    event, people, client = _pending()
    assert finalise(client, event).status_code == 200
    RegisterableEvent.objects.filter(pk=event.pk).update(winner_coin_reward=999)
    assert FinalisationAward.objects.get().share == 30 and EventFinalisation.objects.get().reward == 30
    assert balance_of(people[0][0]) == 30


@pytest.mark.srs("FR-REG-40", scope="infrastructure")
def test_a_stale_expected_reward_or_revision_is_409_and_writes_nothing():
    event, people, client = _pending()
    RegisterableEvent.objects.filter(pk=event.pk).update(winner_coin_reward=50)
    body = _problem(finalise(client, event, reward=30))
    assert (
        body["reason"] == "REWARD_CHANGED"
        and body["current_reward"] == 50
        and "expected_reward" in body["errors"]
    )
    assert _problem(finalise(client, event, reward=50, revision=7))["reason"] == "STALE_REVISION"
    assert (
        EventFinalisation.objects.count() == 0
        and LedgerEntry.objects.filter(type="WINNER_REWARD").count() == 0
    )
    assert _event(event).state == "RESULTS_PENDING"
    assert finalise(client, event, reward=50).status_code == 200  # reloaded: the reward the Admin saw
    assert balance_of(people[0][0]) == 50


def test_a_zero_reward_records_the_award_as_zero_and_posts_nothing():
    event, people, client = _pending(reward=0)
    response = finalise(client, event, reward=0)
    assert response.status_code == 200 and response.json()["total_issued"] == 0
    award = FinalisationAward.objects.get()
    assert (award.share, award.entry_id) == (0, None) and LedgerEntry.objects.filter(
        type="WINNER_REWARD"
    ).count() == 0
    assert _event(event).state == "ADMIN_FINALIZED"


def test_an_event_with_no_placings_finalises_and_issues_nothing():
    event = live_event()
    client = _admin()
    assert (
        post(
            client,
            url(event),
            {"expected_revision": 0, "placements": [], "notes": "Workshop.", "reason": "No placings"},
        ).status_code
        == 201
    )
    assert finalise(client, event).status_code == 200
    assert FinalisationAward.objects.count() == 0 and _event(event).state == "ADMIN_FINALIZED"


@pytest.mark.srs("FR-LDG-5", scope="infrastructure")
def test_a_repeat_of_the_same_revision_is_a_replay_that_writes_nothing():
    event, people, client = _pending()
    assert finalise(client, event).status_code == 200
    audit_before = audit_rows(AuditAction.RESULTS_FINALISED, event).count()
    again = finalise(client, event)
    assert (
        again.status_code == 200 and again.json()["replayed"] is True and again.json()["total_issued"] == 30
    )
    assert LedgerEntry.objects.filter(type="WINNER_REWARD").count() == 1 and balance_of(people[0][0]) == 30
    assert audit_rows(AuditAction.RESULTS_FINALISED, event).count() == audit_before
    other = _problem(finalise(client, event, revision=2))
    assert other["reason"] in ("STALE_REVISION", "EVENT_STATE")


def test_finalising_needs_the_admin_and_results_pending():
    event, _people, _client = _pending()
    for account in (coordinator_of(event), make_account(Role.VOLUNTEER), make_account(Role.COIN_MANAGER)):
        assert finalise(client_for(account), event).status_code == 403
    assert EventFinalisation.objects.count() == 0
    live = live_event()
    assert _problem(finalise(_admin(), live))["reason"] == "EVENT_STATE"
    assert finalise(_admin(), event).status_code == 200


@pytest.mark.srs("FR-REG-40", scope="infrastructure")
def test_the_body_is_checked_strictly_and_a_reason_is_required():
    event, _people, client = _pending()
    path = url(event, "finalize")
    for bad in (
        {"expected_revision": 1, "expected_reward": 30},
        {"expected_revision": 1, "expected_reward": 30, "reason": ""},
        {"expected_revision": "1", "expected_reward": 30, "reason": "r"},
        {"expected_revision": 1, "expected_reward": -1, "reason": "r"},
        {"expected_revision": 1, "expected_reward": True, "reason": "r"},
        {"expected_revision": 0, "expected_reward": 30, "reason": "r"},
        {"expected_revision": 1, "expected_reward": 30, "reason": "r", "extra": 1},
    ):
        assert post(client, path, bad).status_code == 400, bad
    assert post(client, path, raw=b"[]").status_code == 400
    assert EventFinalisation.objects.count() == 0


@pytest.mark.srs("SD-115", scope="infrastructure")
def test_a_suspended_winner_is_still_paid():
    event, people, client = _pending()
    winner = people[0][0]
    Account.objects.filter(pk=winner.pk).update(state=AccountState.SUSPENDED)
    assert finalise(client, event).status_code == 200
    assert balance_of(winner) == 30


@pytest.mark.srs("FR-CFG-17", "FR-REG-42", scope="infrastructure")
def test_a_blocker_for_admin_finalized_refuses_lists_and_writes_nothing_and_a_fault_is_500():
    event, people, client = _pending()
    provider = lambda e: [blockers.Blocker("probe.thing", 2, "Two things remain.", ("X-1", "X-2"))]  # noqa: E731
    blockers.register("ADMIN_FINALIZED", provider)
    try:
        body = _problem(finalise(client, event), 400)
        assert body["reason"] == "BLOCKED" and body["blockers"][0]["refs"] == ["X-1", "X-2"]
        assert EventFinalisation.objects.count() == 0 and balance_of(people[0][0]) == 0
        listed = client.get(f"/api/admin/events/{event.pk}/blockers?target=ADMIN_FINALIZED").json()
        assert listed["blockers"][0]["kind"] == "probe.thing"
    finally:
        blockers.unregister("ADMIN_FINALIZED", provider)

    def broken(_event):
        raise RuntimeError("fault")

    blockers.register("ADMIN_FINALIZED", broken)
    try:
        response = finalise(client, event)
    finally:
        blockers.unregister("ADMIN_FINALIZED", broken)
    assert response.status_code == 500 and EventFinalisation.objects.count() == 0
    assert _event(event).state == "RESULTS_PENDING"


@pytest.mark.srs("FR-REG-40", scope="infrastructure")
def test_a_placed_registration_cancelled_since_blocks_with_placement_not_live():
    event, people, client = _pending()
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', "
                "cancelled_at = statement_timestamp(), cancelled_by_id = participant_id, "
                "cancellation_reason = 'Cancelled' WHERE id = %s",
                [people[1][1].pk],
            )
        ]
    )
    body = _problem(finalise(client, event), 409, "ELIGIBILITY_FAILED")
    assert (
        body["reason"] == "PLACEMENT_NOT_LIVE" and body["blockers"][0]["kind"] == "results.placement_not_live"
    )
    assert body["blockers"][0]["refs"] == [people[1][1].ref]
    assert EventFinalisation.objects.count() == 0 and _event(event).state == "RESULTS_PENDING"


def test_a_resubmission_before_finalising_changes_the_winner():
    event, people, client = _pending()
    first, second, _third = people
    assert submit(client, event, [second[1], first[1]], revision=1, reason="Corrected").status_code == 201
    assert _problem(finalise(client, event, revision=1))["reason"] == "STALE_REVISION"
    assert finalise(client, event, revision=2).status_code == 200
    assert (balance_of(first[0]), balance_of(second[0])) == (0, 30)


def test_a_settled_event_refuses_a_finalisation():
    event = live_event()
    client = _admin()
    RegisterableEvent.objects.filter(pk=event.pk).update(state="SETTLED")
    assert _problem(finalise(client, event))["reason"] == "EVENT_STATE"
