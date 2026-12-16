# ruff: noqa: S101, E501
"""4.9b: assignment from a human-approved attempt, deadlines and the festival-end clamp (FR-CHL-11 to 15;
AT-CHL-01 to 04, 16, 19 to 22; ED-14, ED-17; plan CL-07, CL-10, CL-15)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import DatabaseError, transaction

from apps.audit.models import AuditLog
from apps.challenges import assignment, service
from apps.challenges.models import (
    ChallengeAssignment,
    ChallengePoolVersion,
    ChallengeTrigger,
)
from apps.festival.models import PlatformSettings
from apps.ledger.models import LedgerEntry
from apps.notifications.models import EmailLog
from apps.sidequest import clock
from apps.sidequest.models import Attempt
from tests.challenges.assignment_world import (
    ChallengeWorld,
    cid,
    definition,
    reload,
    trigger_of,
)
from tests.registrations.helpers import set_confirmed
from tests.sidequest.world import ist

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


def configure(**values) -> None:
    PlatformSettings.objects.filter(pk=1).update(**values)


@pytest.mark.srs("AT-CHL-01", "FR-CHL-12", "FR-CHL-13", "FR-CHL-15", "FR-DATA-11")
def test_at_chl_01_one_challenge_is_drawn_from_the_active_approved_pool(world):
    pool = world.pool(definition(name="One"), definition(name="Two"), definition(name="Three"))
    who, row = world.assigned()
    version = ChallengePoolVersion.objects.get(pk=row.pool_version_id)
    assert (version.pool_id, version.version) == (pool.pk, pool.version)
    assert sorted(row.candidate_ids) == sorted(pool.definitions.values_list("pk", flat=True))
    assert row.definition_id in row.candidate_ids
    assert row.terms_snapshot["name"] == row.definition.name
    assert row.assigned_at == ist(1, 10, 0)
    assert row.acceptance_deadline == ist(1, 10, 30) and row.completion_deadline == ist(1, 12, 0)
    assert trigger_of(who).state == "ASSIGNED"

    shown = world.current(who)
    assert [c["challenge_id"] for c in shown] == [row.ref]
    assert shown[0]["name"] == row.definition.name and shown[0]["description"] == "Go to the stall."
    assert shown[0]["can_accept"] is True and shown[0]["unmet"] == ["VERIFICATION"]
    assert not {"candidate_ids", "pool", "participant", "id"} & set(shown[0])

    email = EmailLog.objects.get(template="challenge_assigned")
    assert email.account_id == who.pk and row.assigned_email_id == email.pk
    audit = AuditLog.objects.get(action="challenges.assigned")
    assert audit.participant_id == who.pk and audit.metadata["pool_version"] == version.version
    assert audit.metadata["candidates"] == 3


@pytest.mark.srs("AT-CHL-02", "FR-CHL-3")
@pytest.mark.parametrize("state", ["DRAFT", "PENDING_APPROVAL", "APPROVED"])
def test_at_chl_02_a_pool_that_is_not_active_and_approved_assigns_nothing(world, at, state):
    world.pool(state=state)
    who, _ = world.approved()
    assignment.process_due()
    assert not ChallengeAssignment.objects.exists()
    assert trigger_of(who).state == "PENDING"  # CL-15: retried until the day ends
    at(2, 0, 1)
    assignment.process_due()
    trigger = trigger_of(who)
    assert (trigger.state, trigger.skip_reason) == ("SKIPPED", "NO_ACTIVE_POOL")
    assert (
        AuditLog.objects.get(action="challenges.assignment_skipped").metadata["skip_reason"]
        == "NO_ACTIVE_POOL"
    )


@pytest.mark.srs("FR-CHL-11", scope="infrastructure")
def test_a_pool_activated_later_the_same_day_still_assigns(world, at):
    pool = world.pool(state="APPROVED")
    who, _ = world.approved()
    assignment.process_due()
    service.activate(actor=world.sqm, pool_ref=pool.ref, version=pool.version, correlation_id=cid())
    at(1, 18, 0)  # next_try_at has passed
    assignment.process_due()
    row = ChallengeAssignment.objects.get(participant=who)
    assert row.acceptance_deadline == ist(1, 18, 30)


@pytest.mark.srs("AT-CHL-03", "AT-CHL-19", "FR-CHL-11", "FR-CHL-11a", "ED-17")
def test_at_chl_03_and_19_nothing_is_assigned_before_a_human_approval(world):
    world.pool()
    who, attempt = world.submitted()  # a clean import, review not yet done
    assignment.process_due()
    assert not ChallengeTrigger.objects.exists() and not ChallengeAssignment.objects.exists()
    assignment.on_attempt_approved(attempt.pk, by_human=False)  # an IN_SYSTEM approval never triggers
    assert not ChallengeTrigger.objects.exists()
    world.review(attempt)
    assignment.process_due()
    assert ChallengeAssignment.objects.get().participant_id == who.pk


@pytest.mark.srs("AT-CHL-22", "FR-CHL-11b")
def test_at_chl_22_the_attempt_is_approved_and_rewarded_before_the_challenge_exists(world):
    world.pool()
    who, attempt = world.approved()
    attempt = Attempt.objects.get(pk=attempt.pk)
    assert attempt.state == "REWARDED" and not ChallengeAssignment.objects.exists()
    reward = LedgerEntry.objects.get(pk=attempt.reward_entry_id)
    assignment.process_due()
    row = ChallengeAssignment.objects.get(participant=who)
    order = list(
        AuditLog.objects.filter(action__in=["sidequest.attempt_approved", "challenges.assigned"])
        .order_by("created_at")
        .values_list("action", flat=True)
    )
    assert order == ["sidequest.attempt_approved", "challenges.assigned"]
    assert reward.participant_id == who.pk and row.trigger.attempt_id == attempt.pk


@pytest.mark.srs("AT-CHL-04", "FR-CHL-14", "ED-17")
def test_at_chl_04_one_challenge_a_day_unless_the_allowance_is_higher(world):
    world.pool(definition(name="One"), definition(name="Two"))
    who, first = world.assigned()
    world.approved(who)  # a second approval the same day
    assignment.process_due()
    assert ChallengeTrigger.objects.count() == 1 and ChallengeAssignment.objects.count() == 1
    with transaction.atomic():
        assignment.offer_next(first)  # allowance 1: nothing
    assert ChallengeTrigger.objects.count() == 1

    configure(challenge_daily_allowance=2)
    with transaction.atomic():
        assignment.offer_next(first)
    assignment.process_due()
    rows = list(ChallengeAssignment.objects.filter(participant=who).order_by("pk"))
    assert len(rows) == 2 and rows[0].definition_id != rows[1].definition_id
    with transaction.atomic():
        assignment.offer_next(rows[1])  # seq 2 is the allowance
    assert ChallengeTrigger.objects.count() == 2


@pytest.mark.srs("FR-CHL-14", scope="infrastructure")
def test_an_allowance_lowered_before_the_worker_runs_is_honoured(world):
    world.pool(definition(name="One"), definition(name="Two"))
    configure(challenge_daily_allowance=2)
    who, first = world.assigned()
    with transaction.atomic():
        assignment.offer_next(first)
    configure(challenge_daily_allowance=1)
    assignment.process_due()
    second = ChallengeTrigger.objects.get(participant=who, seq=2)
    assert (second.state, second.skip_reason) == ("SKIPPED", "ALLOWANCE_USED")


@pytest.mark.srs("AT-CHL-20", "FR-CHL-11c", "FR-CHL-11d")
def test_at_chl_20_a_late_approval_gets_the_full_window_from_the_assignment(world, at):
    world.pool(definition(acceptance_offset_minutes=120, completion_offset_minutes=360))
    who, attempt = world.submitted()
    at(1, 19, 0)
    world.review(attempt)
    assignment.process_due()
    row = ChallengeAssignment.objects.get(participant=who)
    assert row.acceptance_deadline == ist(1, 21, 0)
    assert row.completion_deadline == ist(2, 1, 0)  # past the end of the attempt's day (FR-CHL-11d)
    at(2, 0, 30)
    assert world.current(who)[0]["past_deadline"] is True  # still ASSIGNED until the sweep
    assert reload(row).state == "ASSIGNED"


@pytest.mark.srs("FR-CHL-11e", "ED-14")
def test_the_deadline_is_clamped_to_the_end_of_the_festival(world, at):
    world.pool(definition(acceptance_offset_minutes=600, completion_offset_minutes=600))
    who, _ = world.approved()
    configure(festival_end_date=ist(1, 0, 0).date())  # the lab opens on Day 1 only
    at(1, 20, 0)
    assignment.process_due()
    row = ChallengeAssignment.objects.get(participant=who)
    end = ist(1, 0, 0) + timedelta(days=1)
    assert row.acceptance_deadline == end and row.completion_deadline == end


@pytest.mark.srs("AT-CHL-21", "FR-CHL-11e")
def test_at_chl_21_too_short_after_the_clamp_assigns_nothing_and_the_reward_stays(world, at):
    world.pool()
    who, attempt = world.approved()
    configure(festival_end_date=ist(1, 0, 0).date())
    at(1, 23, 30)
    assignment.process_due()
    trigger = trigger_of(who)
    assert (trigger.state, trigger.skip_reason) == ("SKIPPED", "WINDOW_TOO_SHORT")
    assert not ChallengeAssignment.objects.exists()
    assert Attempt.objects.get(pk=attempt.pk).state == "REWARDED"


@pytest.mark.srs("FR-CHL-11e", "ED-14")
def test_the_minimum_window_setting_applies_only_when_the_clamp_shortens(world, at):
    configure(challenge_min_window_minutes=20)
    world.pool(definition(acceptance_offset_minutes=5, completion_offset_minutes=10))
    who, row = world.assigned()  # an unclamped 10 minutes is Admin's own offset, shorter than the minimum
    assert row.completion_deadline == ist(1, 10, 10)
    other, _ = world.approved()
    configure(festival_end_date=ist(1, 0, 0).date())
    at(1, 23, 55)
    assignment.process_due()
    assert trigger_of(other).skip_reason == "WINDOW_TOO_SHORT"


@pytest.mark.srs("FR-CHL-12", scope="infrastructure")
def test_the_draw_leaves_out_held_registrations_ineligible_rules_and_earlier_assignments(world):
    held = world.event_row()
    wanted = world.event_row()
    world.pool(
        definition(
            name="Held",
            requires_registration=True,
            required_event_id=held.pk,
            verification_method="AUTOMATIC",
        ),
        definition(name="Prior", eligibility_rules={"prior_event_ids": [wanted.pk]}),
        definition(name="Open"),
    )
    who = world.registered()
    set_confirmed(who, held)
    _, row = world.assigned(who)
    assert row.terms_snapshot["name"] == "Open" and row.candidate_ids == [row.definition_id]


@pytest.mark.srs("FR-CHL-12", "FR-CHL-17", scope="infrastructure")
def test_a_challenge_is_never_given_twice_and_an_empty_draw_is_recorded(world, at):
    pool = world.pool()
    who, row = world.assigned()
    configure(challenge_daily_allowance=2)
    with transaction.atomic():
        assignment.offer_next(row)
    assignment.process_due()
    second = ChallengeTrigger.objects.get(participant=who, seq=2)
    assert (second.state, second.skip_reason) == ("SKIPPED", "NO_ELIGIBLE_CHALLENGE")
    assert ChallengeAssignment.objects.count() == 1 and pool.definitions.count() == 1


@pytest.mark.srs("AT-CHL-16", "FR-CHL-4", "FR-DATA-11")
def test_at_chl_16_editing_the_definition_leaves_the_participants_terms(world):
    pool = world.pool(definition(reward_coins=8))
    who, row = world.assigned()
    service.update_definition(
        actor=world.sqm,
        pool_ref=pool.ref,
        definition_ref=row.definition.ref,
        changes={"reward_coins": 500, "name": "Changed", "completion_offset_minutes": 900},
        version=pool.version,
        correlation_id=cid(),
    )
    shown = world.current(who)[0]
    assert (shown["reward_coins"], shown["name"]) == (8, "Visit the stall")
    assert reload(row).completion_deadline == ist(1, 12, 0)
    for change in (
        {"terms_snapshot": {}},
        {"completion_deadline": ist(2, 10, 0)},
        {"participant_id": world.admin.pk},
    ):
        with pytest.raises(DatabaseError), transaction.atomic():
            ChallengeAssignment.objects.filter(pk=row.pk).update(**change)
    with pytest.raises(DatabaseError), transaction.atomic():
        ChallengeAssignment.objects.filter(pk=row.pk).delete()


@pytest.mark.srs("FR-CHL-11", scope="infrastructure")
def test_a_swallowed_hook_error_is_recovered_by_reconciliation(world, monkeypatch):
    world.pool()

    def broken(*args, **kwargs):
        raise RuntimeError("injected")

    monkeypatch.setattr(assignment, "_insert_trigger", broken)
    who, attempt = world.approved()
    assert Attempt.objects.get(pk=attempt.pk).state == "REWARDED"  # the approval stands
    assert not ChallengeTrigger.objects.exists()
    monkeypatch.undo()
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 5))
    found = assignment.process_due()
    assert found["reconciled"] == 1 and ChallengeAssignment.objects.get().participant_id == who.pk
