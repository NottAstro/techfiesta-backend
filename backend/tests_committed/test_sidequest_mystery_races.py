# ruff: noqa: S101, S106
"""4.8e Mystery Quest under concurrency (M-1..M-6): real worker connections that commit. Run as its own
session (`pytest tests_committed`; the `sidequest` prefix keeps these committed activities after the
suites that clear events). Worker `first` pauses while it holds its locks, `second` must be seen
blocked by it, then both finish with one serial outcome. The SideQuest clock is pinned to Day 1, 10:00 IST."""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction

from apps.ledger.models import Balance
from apps.registrations.models import Registration
from apps.sidequest import clock, mystery, mystery_verification
from apps.sidequest.models import (
    Attempt,
    MysteryConfigState,
    MysteryQuestConfig,
    QuestActivity,
    SideQuestSettings,
)
from tests.attendance.helpers import live_event
from tests.registrations.helpers import set_confirmed
from tests.sidequest.world import World, ist
from tests_committed.race import committed, pause_race

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-SQ-56b", "FR-SQ-57", scope="infrastructure")]


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))


@pytest.fixture
def world():
    def build():
        QuestActivity.objects.update(active=False)  # one active activity of each kind at a time
        SideQuestSettings.objects.filter(pk=1).update(lookup_limit_per_window=10000)
        return World(tag=uuid.uuid4().hex[:6])

    w = committed(build)
    yield w

    def retire():  # one ACTIVE Mystery Quest per day, and this database outlives the test
        for cfg in MysteryQuestConfig.objects.filter(state=MysteryConfigState.ACTIVE):
            mystery.retire_config(actor=w.admin, quest_ref=cfg.ref, version=cfg.version, correlation_id=cid())

    committed(retire)


def cid() -> uuid.UUID:
    return uuid.uuid4()


def participant(w: World):
    def build():
        with transaction.atomic():  # an order and its items are checked together at commit
            return w.registered()

    return committed(build)


def quest(w: World, *, activate: bool = True, coin_reward: int = 30, **fields) -> MysteryQuestConfig:
    def build():
        lvl = mystery.create_level(
            actor=w.admin,
            event_id=w.event.pk,
            code=f"M{uuid.uuid4().hex[:8].upper()}",
            label="Level",
            reward_coins=coin_reward,
            correlation_id=cid(),
        )
        cfg = mystery.create_config(
            actor=w.admin,
            festival_day=1,
            title="Race",
            description="Race",
            level_id=lvl.pk,
            opens_local="09:00",
            closes_local="18:00",
            coin_reward=coin_reward,
            correlation_id=cid(),
            **fields,
        )
        mystery.submit_config(actor=w.admin, quest_ref=cfg.ref, version=1, correlation_id=cid())
        mystery.approve_config(
            actor=w.admin, quest_ref=cfg.ref, version=1, activate=activate, correlation_id=cid()
        )
        return MysteryQuestConfig.objects.get(pk=cfg.pk)

    return committed(build)


def answer(p, text: str = "Orion"):
    return lambda: mystery_verification.submit_clue_answer(
        participant_id=p.pk, answer=text, correlation_id=cid()
    )


def edit(w: World, cfg, reward: int):
    return lambda: mystery.update_config(
        actor=w.admin,
        quest_ref=cfg.ref,
        changes={"coin_reward": reward},
        version=1,
        reason="Edit",
        correlation_id=cid(),
    )


def coins(p) -> int:
    return Balance.objects.get(participant=p).balance


def test_m1_two_correct_answers_at_once_pay_once(monkeypatch, observer, world):
    p = participant(world)
    cfg = quest(world, activity_kind="CLUE", expected_answer="Orion", attempt_limit=2)
    results = pause_race(
        monkeypatch, observer, answer(p), answer(p), owner=mystery_verification, name="_create_attempt"
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409)
    assert Attempt.objects.filter(participant=p, mystery_config=cfg).count() == 1
    assert coins(p) == 30


def test_m2_two_activations_for_one_day_leave_one_active(monkeypatch, observer, world):
    first = quest(world, activate=False, activity_kind="MANUAL")
    second = quest(world, activate=False, activity_kind="MANUAL")

    def activate(cfg):
        return lambda: mystery.activate_config(
            actor=world.admin, quest_ref=cfg.ref, version=1, correlation_id=cid()
        )

    results = pause_race(
        monkeypatch, observer, activate(first), activate(second), owner=mystery.audit, name="record"
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409)
    assert MysteryQuestConfig.objects.filter(festival_day=1, state=MysteryConfigState.ACTIVE).count() == 1


def test_m3_two_edits_of_one_version_apply_one(monkeypatch, observer, world):
    cfg = quest(world, activity_kind="CLUE", expected_answer="Orion", attempt_limit=2)
    results = pause_race(
        monkeypatch, observer, edit(world, cfg, 90), edit(world, cfg, 110), owner=mystery.audit, name="record"
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409)
    cfg.refresh_from_db()
    assert (cfg.version, cfg.coin_reward, cfg.state) == (2, 90, MysteryConfigState.PENDING_APPROVAL)


def test_m4_two_attendance_deliveries_complete_once(monkeypatch, observer, world):
    p = participant(world)

    def workshop():
        with transaction.atomic():
            return live_event(f"Race workshop {uuid.uuid4().hex[:6]}")

    target = committed(workshop)

    def confirm():
        with transaction.atomic():
            return set_confirmed(p, target)

    registration = committed(confirm)
    cfg = quest(world, activity_kind="SESSION_ATTENDANCE", target_event_id=target.pk, attempt_limit=2)

    def deliver():
        return mystery_verification.on_session_attended(
            registration_id=Registration.objects.get(pk=registration.pk).pk,
            event_id=target.pk,
            participant_id=p.pk,
            staff_id=world.admin.pk,
            attended_at=ist(1, 10, 0),
            correlation_id=cid(),
        )

    results = pause_race(
        monkeypatch, observer, deliver, deliver, owner=mystery_verification, name="_create_attempt"
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert Attempt.objects.filter(participant=p, mystery_config=cfg).count() == 1
    assert coins(p) == 30


def test_m5_an_edit_waits_for_the_answer_being_judged(monkeypatch, observer, world):
    p = participant(world)
    cfg = quest(world, activity_kind="CLUE", expected_answer="Orion", attempt_limit=2)
    results = pause_race(
        monkeypatch,
        observer,
        answer(p),
        edit(world, cfg, 90),
        owner=mystery_verification,
        name="_create_attempt",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    attempt = Attempt.objects.select_related("mystery_config_version").get(participant=p, mystery_config=cfg)
    assert attempt.mystery_config_version.version == 1
    assert coins(p) == 30  # the terms in force when the answer was judged (FR-SQ-57)


def test_m6_two_staff_verifications_pay_once(monkeypatch, observer, world):
    p = participant(world)
    cfg = quest(world, activity_kind="MANUAL", attempt_limit=3)

    def verify():
        return mystery_verification.verify_completion(
            actor_id=world.admin.pk,
            identifier_type="unique_user_id",
            identifier=p.unique_user_id,
            reason="Seen",
            approve=True,
            correlation_id=cid(),
        )

    results = pause_race(
        monkeypatch, observer, verify, verify, owner=mystery_verification, name="_create_attempt"
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409)
    assert Attempt.objects.filter(participant=p, mystery_config=cfg).count() == 1
    assert coins(p) == 30
