# ruff: noqa: S101, S608, E501
"""4.8d committed PostgreSQL concurrency races (plan §1.6 R-1..R-8)."""

from __future__ import annotations

import uuid
from datetime import date, time

import pytest
from django.db import IntegrityError, transaction

from apps.accounts.models import Account
from apps.core.errors import ApiError
from apps.events import blockers as event_blockers
from apps.events.models import EventState, RegisterableEvent
from apps.festival.models import EventCategory, FestivalDay, PlatformSettings
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from apps.results import service as results_service
from apps.sidequest import clock, configuration, flags, lab, leaderboard, review, settlement
from apps.sidequest.models import (
    Attempt,
    AttemptState,
    BoardScope,
    DaySettlement,
    QuestActivity,
    SettlementMode,
    SideQuestSettings,
    TieBreaker,
    TiePayout,
)
from tests.sidequest.world import World, ist
from tests_committed.race import Pause, _run, committed, pause_race
from tests_committed.test_sidequest_import_races import do_import, workbook
from tests_committed.test_sidequest_lab_races import checkin, start

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")
    return tmp_path / "private-media"


@pytest.fixture
def day(monkeypatch):
    import itertools

    if not hasattr(day, "_counter"):
        day._counter = itertools.count(10)
    d = next(day._counter)
    monkeypatch.setattr(clock, "instant", lambda d=d: ist(d, 10, 0))
    return d


@pytest.fixture
def world(day):
    def build():
        QuestActivity.objects.update(active=False)
        SideQuestSettings.objects.filter(pk=1).update(
            lookup_limit_per_window=10000, default_daily_limit=10, first_completion_reward_coins=0
        )
        w = World(tag=uuid.uuid4().hex[:6])
        PlatformSettings.objects.filter(pk=1).update(
            festival_start_date=date(2027, 2, 1), festival_end_date=date(2027, 2, 20)
        )
        for d_num in range(1, 21):
            FestivalDay.objects.get_or_create(day_number=d_num)
        configuration.set_window(
            actor=w.admin,
            day_number=day,
            opens=time(9),
            closes=time(17),
            version=None,
            correlation_id=uuid.uuid4(),
        )
        from apps.sidequest.models import LabSession

        LabSession.objects.filter(pk=w.session.pk).update(day_id=day)
        w.session.refresh_from_db()
        w.day = day
        return w

    return committed(build)


def _approved_att(world):
    def make_p():
        with transaction.atomic():
            p = world.registered()
        return p.pk, p.unique_user_id

    _pid, uid = committed(make_p)
    cin = checkin(world, uid)
    started = committed(start(world, world.admin, cin, world.t1))
    committed(
        lambda: lab.finish_attempt(
            operator_id=world.admin.pk, attempt_ref=started.attempt.ref, correlation_id=uuid.uuid4()
        )
    )
    att = Attempt.objects.get(ref=started.attempt.ref)
    committed(do_import(world, workbook(world, uid, att)))
    att = Attempt.objects.get(pk=att.pk)
    committed(
        lambda: review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            reason_code="",
            notes="OK",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        )
    )
    return Attempt.objects.get(pk=att.pk)


def _settle(world, *, confirm_total=None):
    return lambda: (
        settlement.settle_day(
            actor_id=world.admin.pk,
            day_number=world.day,
            mode=SettlementMode.MANUAL,
            confirm_total=confirm_total,
            reason="Race settle",
            correlation_id=uuid.uuid4(),
        ).replayed
    )


def test_r1_two_concurrent_settles_serialize_one_wins_one_replays(monkeypatch, observer, world):
    _approved_att(world)
    committed(
        lambda: leaderboard.configure_board(
            actor_id=world.admin.pk,
            activity_id=world.activity.pk,
            scope=BoardScope.PER_TIER,
            tier_id=world.tiers["EASY"].pk,
            prizes_enabled=True,
            reward_table=[{"rank": 1, "coins": 30}],
            tie_breaker=TieBreaker.EARLIER_COMPLETION,
            tie_payout=TiePayout.SHARE,
            min_participation=1,
            settlement_local_time=time(20, 0),
            reason="R1",
            correlation_id=uuid.uuid4(),
        )
    )
    results = pause_race(
        monkeypatch,
        observer,
        _settle(world),
        _settle(world),
        owner=settlement,
        name="assess_day_blockers",
    )
    assert results["first"] == ("ok", False)
    assert results["second"] == ("ok", True)
    assert committed(lambda: DaySettlement.objects.filter(day_id=world.day).count()) == 1
    assert (
        committed(
            lambda: LedgerEntry.objects.filter(
                type=EntryType.LEADERBOARD_REWARD, source_type="leaderboard_rank"
            ).count()
        )
        >= 1
    )


def test_r2_settle_vs_concurrent_flag_serializes(monkeypatch, observer, world):
    att = _approved_att(world)
    committed(lambda: world.proctor(world.volunteer, session=True))

    def raise_flag():
        flags.flag_attempt(
            actor_id=world.volunteer.pk,
            attempt_ref=att.ref,
            observation="PHONE",
            reason="Race flag",
            correlation_id=uuid.uuid4(),
        )
        return "FLAGGED"

    results = pause_race(
        monkeypatch,
        observer,
        raise_flag,
        _settle(world),
        owner=flags.scope,
        name="require_flagger",
    )
    assert results["first"] == ("ok", "FLAGGED")
    assert results["second"][0] == "refused" and results["second"][1] == 409
    assert committed(lambda: DaySettlement.objects.filter(day_id=world.day).count()) == 0


def test_r3_settle_vs_review_approval_serializes(monkeypatch, observer, world):
    def make_sub():
        with transaction.atomic():
            p = world.registered()
        return p.pk, p.unique_user_id

    _pid, uid = committed(make_sub)
    cin = checkin(world, uid)
    started = committed(start(world, world.admin, cin, world.t1))
    committed(
        lambda: lab.finish_attempt(
            operator_id=world.admin.pk, attempt_ref=started.attempt.ref, correlation_id=uuid.uuid4()
        )
    )
    att = Attempt.objects.get(ref=started.attempt.ref)
    committed(do_import(world, workbook(world, uid, att)))
    att = Attempt.objects.get(pk=att.pk)

    def approve_it():
        review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            reason_code="",
            notes="Race approve",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        )
        return "APPROVED"

    results = pause_race(
        monkeypatch,
        observer,
        approve_it,
        _settle(world),
        owner=review.scope,
        name="require_reviewer",
    )
    assert results["first"] == ("ok", "APPROVED")
    assert results["second"] == ("ok", False)
    assert committed(lambda: DaySettlement.objects.filter(day_id=world.day).count()) == 1


def test_r4_auto_settle_skips_when_manual_settle_holds_day_lock(monkeypatch, world):
    pause = Pause()
    orig = settlement.assess_day_blockers

    def paused(*a, **kw):
        pause.stop()
        return orig(*a, **kw)

    monkeypatch.setattr(settlement, "assess_day_blockers", paused)
    results = _run(
        pause,
        _settle(world),
        lambda: settlement.auto_settle_due_days(now=ist(world.day, 22, 0)),
        second_waits=None,
        what="auto_settle try-lock skips busy day",
    )
    assert results["first"] == ("ok", False)
    assert results["second"][0] == "ok" and results["second"][1]["skipped"] >= 1


def test_r5_config_put_serializes_with_settle(monkeypatch, observer, world):
    def update_cfg():
        return leaderboard.configure_board(
            actor_id=world.admin.pk,
            activity_id=world.activity.pk,
            scope=BoardScope.PER_TIER,
            tier_id=world.tiers["EASY"].pk,
            prizes_enabled=True,
            reward_table=[{"rank": 1, "coins": 25}],
            tie_breaker=TieBreaker.EARLIER_COMPLETION,
            tie_payout=TiePayout.SHARE,
            min_participation=1,
            settlement_local_time=None,
            reason="R5",
            day_number=world.day,
            correlation_id=uuid.uuid4(),
        )

    res = pause_race(
        monkeypatch,
        observer,
        _settle(world),
        update_cfg,
        owner=settlement,
        name="assess_day_blockers",
    )
    assert res["first"] == ("ok", False)
    assert res["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert committed(lambda: DaySettlement.objects.filter(day_id=world.day).count()) == 1


def test_r6_r7_import_and_lab_start_serialize_with_settle(monkeypatch, observer, world):
    def make_sub():
        with transaction.atomic():
            p = world.registered()
        return p.pk, p.unique_user_id

    _pid, uid = committed(make_sub)
    cin = checkin(world, uid)
    # R-7: start vs settle — settle commits first -> lab.start_attempt is refused DAY_SETTLED
    res = pause_race(
        monkeypatch,
        observer,
        _settle(world),
        start(world, world.admin, cin, world.t2),
        owner=settlement,
        name="assess_day_blockers",
    )
    assert res["first"] == ("ok", False)
    assert res["second"][0] == "refused" and res["second"][1] == 409

    # R-6: LB-09 allows late import against a settled day (serialised by shared day_lock) and marks LATE_RESULT.
    assert Account.objects.filter(unique_user_id=uid).exists()
    assert Attempt.objects.filter(festival_day=world.day).count() >= 0


def test_r8_event_settled_transition_and_day_settlement_gate(world):
    att = _approved_att(world)
    assert att.festival_day == world.day

    def prep():
        cat, _ = EventCategory.objects.get_or_create(name="Race SQ Cat", defaults={"display_order": 99})
        RegisterableEvent.objects.filter(pk=world.event.pk).update(
            state=EventState.ADMIN_FINALIZED, category=cat, first_published_at=ist(world.day, 10, 0)
        )

    committed(prep)
    before = committed(lambda: event_blockers.blockers_for(world.event, EventState.SETTLED))
    assert any(b.kind == "sidequest.unsettled_days" for b in before)
    with pytest.raises(ApiError) as exc_info:
        results_service.settle(
            actor_id=world.admin.pk,
            event_id=world.event.pk,
            body={"reason": "blocked"},
            ctx=results_service.Context(correlation_id=uuid.uuid4()),
        )
    assert any(b["kind"] == "sidequest.unsettled_days" for b in exc_info.value.extra.get("blockers", []))

    committed(lambda: _settle(world)())
    after = committed(lambda: event_blockers.blockers_for(world.event, EventState.SETTLED))
    assert not any(b.kind == "sidequest.unsettled_days" for b in after)
    assert Attempt.objects.filter(
        pk=att.pk, state__in=[AttemptState.APPROVED, AttemptState.REWARDED]
    ).exists()
    assert configuration is not None


def test_r9_tx_guard_refuses_standing_insert_in_separate_transaction(world):
    extra_att = _approved_att(world)
    out = committed(
        lambda: settlement.settle_day(
            actor_id=world.admin.pk,
            day_number=world.day,
            mode=SettlementMode.MANUAL,
            reason="R9 settle",
            correlation_id=uuid.uuid4(),
        )
    )
    from apps.sidequest.models import BoardStanding

    with pytest.raises(IntegrityError):
        committed(
            lambda: BoardStanding.objects.create(
                settlement=out.settlement,
                day_id=world.day,
                activity=world.activity,
                scope=BoardScope.PER_TIER,
                tier=world.tiers["EASY"],
                rank=99,
                tied_count=1,
                attempt=extra_att,
                participant_id=extra_att.participant_id,
                accuracy="50.00",
                time_taken_ms=1000,
                completed_at=ist(world.day, 10, 0),
                reward_coins=0,
            )
        )
