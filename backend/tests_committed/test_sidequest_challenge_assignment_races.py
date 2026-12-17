# ruff: noqa: S101
"""4.9b concurrency on real committed connections (plan races C-1, C-2, C-5, C-6 and the trigger worker). The
`sidequest` prefix keeps the committed rows after the suites that change the festival days."""

from __future__ import annotations

import threading
import uuid

import pytest
from django.db import transaction

from apps.challenges import assignment, lifecycle, participation, service, sweep
from apps.challenges.models import (
    ChallengeAssignment,
    ChallengePool,
    ChallengeTrigger,
    PoolState,
)
from apps.ledger.models import LedgerEntry
from apps.sidequest import clock
from apps.sidequest.models import QuestActivity, SideQuestSettings
from tests.challenges.assignment_world import ChallengeWorld, definition, go_live
from tests.sidequest.world import ist
from tests_committed.race import committed, pause_race
from tests_committed.test_sidequest_review_races import _submitted

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-CHL-8", "FR-CHL-14", scope="infrastructure")]

FEE = 5


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    """Day 1, 10:00 for everyone; a thread named in `late` reads 11:00, past the acceptance deadline."""
    late: set[str] = set()
    monkeypatch.setattr(
        clock, "instant", lambda: ist(1, 11 if threading.current_thread().name in late else 10, 0)
    )
    return late


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


@pytest.fixture(autouse=True)
def _no_dispatch(monkeypatch):
    """These tests commit, so the approval's `on_commit` would run the eager task before the race starts. A
    lost dispatch is what the minute sweep is for; each test processes its own trigger."""
    monkeypatch.setattr(assignment, "_dispatch", lambda trigger_id: None)


@pytest.fixture
def world():
    shared = ("lookup_limit_per_window", "default_daily_limit", "first_completion_reward_coins")
    before = {}

    def build():
        before.update(SideQuestSettings.objects.values(*shared).get(pk=1))
        ChallengePool.objects.filter(state=PoolState.ACTIVE).update(state=PoolState.RETIRED)
        ChallengeTrigger.objects.filter(state="PENDING").update(state="SKIPPED", skip_reason="NO_ACTIVE_POOL")
        QuestActivity.objects.update(active=False)
        SideQuestSettings.objects.filter(pk=1).update(
            lookup_limit_per_window=10000, default_daily_limit=10, first_completion_reward_coins=25
        )
        return ChallengeWorld(tag=uuid.uuid4().hex[:6])

    yield committed(build)

    def restore():  # this database outlives the test: later suites count coins
        ChallengePool.objects.filter(state=PoolState.ACTIVE).update(state=PoolState.RETIRED)
        SideQuestSettings.objects.filter(pk=1).update(**before)
        go_live(None)  # as this database started: later suites issue nothing by accident

    committed(restore)


def approved(world):
    """A human-approved attempt, its trigger still pending."""
    pid, _, attempt = _submitted(world)
    committed(lambda: world.review(attempt))
    return pid, committed(lambda: ChallengeTrigger.objects.get(participant_id=pid).pk)


def assigned(world, **over):
    committed(lambda: world.pool(definition(**over)))
    pid, trigger_id = approved(world)
    committed(lambda: assignment.process(trigger_id))

    def read():
        row = ChallengeAssignment.objects.get(participant_id=pid)
        return row.participant, row

    return committed(read)


def accepting(who, row):
    return lambda: participation.accept(account=who, ref=row.ref, correlation_id=uuid.uuid4()).state


def stored(row):
    def read():
        fees = LedgerEntry.objects.filter(source_type="challenge_assignment", source_id=str(row.pk))
        return ChallengeAssignment.objects.get(pk=row.pk).state, fees.count()

    return committed(read)


def test_c1_two_accepts_debit_one_fee(world, monkeypatch, observer):
    who, row = assigned(world, is_free=False, acceptance_fee=FEE)
    results = pause_race(
        monkeypatch,
        observer,
        accepting(who, row),
        accepting(who, row),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", "COMPLETION_PENDING")
    assert results["second"][:2] == ("refused", 409)
    assert stored(row) == ("COMPLETION_PENDING", 1)


def test_c2_the_sweep_skips_an_assignment_being_accepted(world, monkeypatch, observer, _clock):
    who, row = assigned(world, is_free=False, acceptance_fee=FEE)
    _clock.add("second")
    results = pause_race(
        monkeypatch,
        observer,
        accepting(who, row),
        sweep.expire_due,
        owner=lifecycle,
        name="lock_for_update",
        second_blocks=False,
    )
    assert results["first"] == ("ok", "COMPLETION_PENDING") and results["second"] == ("ok", 0)
    assert stored(row) == ("COMPLETION_PENDING", 1)


def test_c2_an_accept_that_waits_for_the_expiry_is_refused(world, monkeypatch, observer, _clock):
    who, row = assigned(world, is_free=False, acceptance_fee=FEE)
    _clock.add("first")
    results = pause_race(
        monkeypatch,
        observer,
        sweep.expire_due,
        accepting(who, row),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", 1)
    assert results["second"][:2] == ("refused", 409)
    assert stored(row) == ("EXPIRED", 0)


def test_two_workers_on_one_trigger_give_one_assignment(world, monkeypatch, observer):
    committed(lambda: world.pool())
    pid, trigger_id = approved(world)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: assignment.process(trigger_id),
        lambda: assignment.process(trigger_id),
        owner=assignment,
        name="_create",
        second_blocks=False,
    )
    assert results["first"] == ("ok", "ASSIGNED") and results["second"] == ("ok", "BUSY")
    assert committed(lambda: ChallengeAssignment.objects.filter(participant_id=pid).count()) == 1


def test_c5_two_approval_hooks_for_one_day_leave_one_trigger(world, monkeypatch, observer):
    pid, _, attempt = _submitted(world)
    committed(lambda: go_live(None))  # approve without the hook leaving a trigger (ED-C32)
    committed(lambda: world.review(attempt))
    committed(go_live)

    def hook():
        with transaction.atomic():
            assignment.on_attempt_approved(attempt.pk, by_human=True)

    pause_race(monkeypatch, observer, hook, hook, owner=assignment, name="_insert_trigger")
    assert committed(lambda: ChallengeTrigger.objects.filter(participant_id=pid).count()) == 1


def change(world, pool):
    ref = committed(lambda: pool.definitions.get().ref)
    return lambda: (
        service.update_definition(
            actor=world.sqm,
            pool_ref=pool.ref,
            definition_ref=ref,
            changes={"reward_coins": 500},
            version=pool.version,
            correlation_id=uuid.uuid4(),
        )[0].state
    )


def test_c6_an_edit_waits_for_the_draw_which_keeps_the_approved_terms(world, monkeypatch, observer):
    pool = committed(lambda: world.pool())
    pid, trigger_id = approved(world)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: assignment.process(trigger_id),
        change(world, pool),
        owner=assignment,
        name="_active_pool",
    )
    assert results["first"] == ("ok", "ASSIGNED")
    assert results["second"] == ("ok", PoolState.PENDING_APPROVAL)
    terms = committed(lambda: ChallengeAssignment.objects.get(participant_id=pid).terms_snapshot)
    assert terms["reward_coins"] == 8


def test_c6_a_draw_that_waits_for_an_edit_keeps_the_trigger_pending(world, monkeypatch, observer):
    pool = committed(lambda: world.pool())
    pid, trigger_id = approved(world)
    results = pause_race(
        monkeypatch,
        observer,
        change(world, pool),
        lambda: assignment.process(trigger_id),
        owner=service,
        name="_apply",
    )
    assert results["second"] == ("ok", "PENDING")
    assert not committed(lambda: ChallengeAssignment.objects.filter(participant_id=pid).exists())
