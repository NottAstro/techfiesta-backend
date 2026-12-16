# ruff: noqa: S101
"""The owner's rule of 17 December (ED-C28) on a three-day festival: eligibility for the daily challenge is
judged on the SideQuest submission, never on the approval time; the deadlines stay those of SRS v1.4
(FR-CHL-11c to 11e, AT-CHL-21)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.challenges import assignment
from apps.challenges.models import ChallengeAssignment, ChallengeTrigger
from apps.ledger.models import LedgerEntry
from apps.sidequest import clock
from apps.sidequest.models import Attempt
from tests.challenges.assignment_world import ChallengeWorld, trigger_of
from tests.sidequest.world import LAB, call, do_checkin, do_start, ist, signed_in

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def at(monkeypatch):
    state = {"moment": ist(1, 10, 0)}
    monkeypatch.setattr(clock, "instant", lambda: state["moment"])

    def move(day: int = 1, hour: int = 10, minute: int = 0):
        state["moment"] = ist(day, hour, minute)

    return move


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


@pytest.fixture
def world(db):
    return ChallengeWorld()


def rewards_of(attempt) -> int:
    attempt = Attempt.objects.get(pk=attempt.pk)
    assert attempt.state == "REWARDED" and attempt.reward_entry_id is not None
    return LedgerEntry.objects.filter(participant_id=attempt.participant_id).count()


def refused_but_kept(who, attempt, approved_at) -> None:
    """No challenge, and everything about the eligibility is still on record through the attempt."""
    trigger = trigger_of(who)
    assert (trigger.state, trigger.skip_reason) == ("SKIPPED", "WINDOW_TOO_SHORT")
    assert (trigger.festival_day, trigger.attempt_id) == (1, attempt.pk)
    kept = trigger.attempt
    assert kept.completed_at == ist(1, 10, 0) and kept.submitted_at is not None
    assert kept.reviewed_at == approved_at
    assert not ChallengeAssignment.objects.exists()
    assert not LedgerEntry.objects.filter(source_type="challenge_assignment").exists()


@pytest.mark.srs("FR-CHL-11c", "FR-CHL-11d", "ED-17")
@pytest.mark.parametrize("approval_day", [1, 2, 3])
def test_a_day_1_submission_is_assigned_whenever_it_is_approved_in_time(world, at, approval_day):
    world.pool()
    who, attempt = world.submitted()
    at(approval_day, 11, 0)
    world.review(attempt)
    assignment.process_due()
    row = ChallengeAssignment.objects.get(participant=who)
    assert (row.festival_day, row.definition.pool.festival_day) == (1, 1)
    assert row.acceptance_deadline == ist(approval_day, 11, 30)  # from the assignment, never extended
    assert row.completion_deadline == ist(approval_day, 13, 0)


@pytest.mark.srs("FR-CHL-11c", scope="infrastructure")
def test_a_worker_that_runs_days_later_still_assigns(world, at):
    world.pool()
    who, _ = world.approved()
    at(3, 10, 0)
    assignment.process_due()
    assert ChallengeAssignment.objects.get(participant=who).festival_day == 1


@pytest.mark.srs("FR-CHL-11c", scope="infrastructure")
def test_reconciliation_recovers_an_approval_of_an_earlier_day(world, at, monkeypatch):
    world.pool()
    with monkeypatch.context() as lost:
        lost.setattr(assignment, "_insert_trigger", lambda *args, **kwargs: None)
        who, _ = world.approved()
    at(3, 10, 0)
    assert assignment.reconcile() == 1
    assignment.process_due()
    assert ChallengeAssignment.objects.get(participant=who).festival_day == 1


@pytest.mark.srs("AT-CHL-21", "FR-CHL-11e")
@pytest.mark.parametrize("pool_state", ["ACTIVE", "none"])
def test_approval_after_the_festival_assigns_nothing_and_keeps_the_record(world, at, pool_state):
    if pool_state == "ACTIVE":
        world.pool()
    who, attempt = world.submitted()
    at(4, 10, 0)
    world.review(attempt)
    assignment.process_due()
    refused_but_kept(who, attempt, ist(4, 10, 0))
    assert rewards_of(attempt) >= 1  # the SideQuest reward is paid regardless


@pytest.mark.srs("AT-CHL-21", "FR-CHL-11e")
def test_approval_too_late_for_a_usable_window_assigns_nothing_and_pays_the_reward(world, at):
    world.pool()
    who, attempt = world.submitted()
    at(3, 23, 30)
    world.review(attempt)
    assignment.process_due()
    refused_but_kept(who, attempt, ist(3, 23, 30))
    assert rewards_of(attempt) >= 1


@pytest.mark.srs("FR-CHL-11d", "FR-CHL-11e", scope="infrastructure")
def test_a_late_approval_with_the_minimum_left_is_clamped_and_assigned(world, at):
    world.pool()
    who, attempt = world.submitted()
    at(3, 23, 0)
    world.review(attempt)
    assignment.process_due()
    row = ChallengeAssignment.objects.get(participant=who)
    end = ist(3, 0, 0) + timedelta(days=1)
    assert (row.acceptance_deadline, row.completion_deadline) == (ist(3, 23, 30), end)


@pytest.mark.srs("FR-CHL-11", scope="infrastructure")
def test_a_submission_outside_the_attempt_rules_earns_no_challenge(world, at):
    """The eligible period is the attempt rules': a Lab start inside the operating window of a festival day,
    or a retrospective record whose start is on a festival day. Outside it there is no attempt to approve."""
    world.pool()
    who = world.registered()
    api = signed_in(world.admin)
    checkin = do_checkin(api, world, who).json()["checkin"]["ref"]
    at(1, 23, 0)
    late = do_start(api, checkin, external_handle="late1")
    assert late.json()["code"] == "OUTSIDE_OPERATING_WINDOW"
    at(2, 10, 0)
    before = {
        "unique_user_id": who.unique_user_id,
        "tier_id": world.tiers["EASY"].pk,
        "terminal": world.t1.code,
        "external_handle": "paper1",
        "started_at": (ist(1, 9, 30) - timedelta(days=1)).isoformat(),
        "completed_at": (ist(1, 9, 45) - timedelta(days=1)).isoformat(),
        "reason": "A paper record from before the festival.",
    }
    assert call(api, "POST", f"{LAB}/attempts/retrospective", before).status_code == 400
    assert assignment.reconcile() == 0
    assignment.process_due()
    assert not ChallengeTrigger.objects.exists() and not Attempt.objects.exists()


@pytest.mark.srs("FR-CHL-14", "FR-CHL-27", "ED-17")
def test_a_repeated_approval_adds_no_reward_and_no_challenge(world, at):
    world.pool()
    who, attempt = world.submitted()
    at(2, 11, 0)
    world.review(attempt)
    assignment.process_due()
    paid = rewards_of(attempt)
    again = call(
        signed_in(world.sqm),
        "POST",
        f"{LAB}/attempts/{attempt.ref}/review",
        {"decision": "APPROVE", "notes": "Again", "version": Attempt.objects.get(pk=attempt.pk).version},
    )
    assert again.status_code == 409, again.content
    assignment.on_attempt_approved(attempt.pk, by_human=True)  # the hook delivered twice
    assert assignment.reconcile() == 0
    assignment.process_due()
    assert rewards_of(attempt) == paid
    assert ChallengeTrigger.objects.count() == 1 == ChallengeAssignment.objects.count()
