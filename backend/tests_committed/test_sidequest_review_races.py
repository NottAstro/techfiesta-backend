# ruff: noqa: S101, S608, E501
"""4.8c concurrency tests on real committed PostgreSQL connections (plan C.6, races R-b3 and R-c1..R-c9)."""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.services import staff_accounts
from apps.events.models import EventState, RegisterableEvent
from apps.festival.models import EventCategory
from apps.ledger import corrections
from apps.ledger.models import LedgerEntry
from apps.results import service as results_service
from apps.sidequest import clock, flags, lab, reversal_due, review
from apps.sidequest.models import (
    Attempt,
    AttemptState,
    FirstCompletion,
    FlagResolution,
    QuestActivity,
    SideQuestSettings,
)
from tests.sidequest.world import World, ist, person
from tests_committed.race import Pause, _run, blocked_by, committed
from tests_committed.test_sidequest_import_races import do_import, finished_attempt, workbook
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
def world():
    def build():
        QuestActivity.objects.update(active=False)
        SideQuestSettings.objects.filter(pk=1).update(
            lookup_limit_per_window=10000, default_daily_limit=10, first_completion_reward_coins=25
        )
        return World(tag=uuid.uuid4().hex[:6])

    return committed(build)


def _submitted(world, *, pid: int | None = None, uid: str | None = None, terminal=None):
    if pid is None or uid is None:

        def make_p():
            with transaction.atomic():
                p = world.registered()
            return p.pk, p.unique_user_id

        pid, uid = committed(make_p)
    cin = checkin(world, uid)
    started = committed(start(world, world.admin, cin, terminal or world.t1))
    committed(
        lambda: lab.finish_attempt(
            operator_id=world.admin.pk, attempt_ref=started.attempt.ref, correlation_id=uuid.uuid4()
        )
    )
    att = Attempt.objects.get(ref=started.attempt.ref)
    committed(do_import(world, workbook(world, uid, att)))
    return pid, uid, Attempt.objects.get(pk=att.pk)


def test_r_b3_flag_and_import_serialize_and_flag_governs(monkeypatch, observer, world):
    _, uid, att = finished_attempt(world)
    pause = Pause()
    original = flags.scope.require_flagger

    def wrapped(*a, **k):
        val = original(*a, **k)
        pause.stop()
        return val

    monkeypatch.setattr(flags.scope, "require_flagger", wrapped)
    results = _run(
        pause,
        lambda: flags.flag_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            observation="PHONE",
            reason="Race R-b3 flag",
            correlation_id=uuid.uuid4(),
        ),
        do_import(world, workbook(world, uid, att)),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="attempt lock between flag and import",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    reloaded = Attempt.objects.get(pk=att.pk)
    assert reloaded.state == AttemptState.FLAGGED and reloaded.result_row_id is not None


def test_r_c1_two_reviewers_approve_one_attempt_at_once(monkeypatch, observer, world):
    _, _, att = _submitted(world)
    pause = Pause()
    original = review.rewards.issue_for_approved

    def wrapped(**kw):
        out = original(**kw)
        pause.stop()
        return out

    monkeypatch.setattr(review.rewards, "issue_for_approved", wrapped)
    results = _run(
        pause,
        lambda: review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        ),
        lambda: review.review_attempt(
            actor_id=world.admin.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="attempt/balance locks for concurrent approval",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)
    assert LedgerEntry.objects.filter(source_type="quest_attempt", source_id=att.ref).count() == 1


def test_r_c2_flag_before_approval_refuses_stale_approval(monkeypatch, observer, world):
    _, _, att = _submitted(world)
    loaded_ver = att.version
    pause = Pause()
    original = flags.scope.require_flagger

    def wrapped(*a, **k):
        val = original(*a, **k)
        pause.stop()
        return val

    monkeypatch.setattr(flags.scope, "require_flagger", wrapped)
    results = _run(
        pause,
        lambda: flags.flag_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            observation="PHONE",
            reason="Pre-approval flag",
            correlation_id=uuid.uuid4(),
        ),
        lambda: review.review_attempt(
            actor_id=world.admin.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            expected_version=loaded_ver,
            correlation_id=uuid.uuid4(),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="attempt lock between flag and approval",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)
    reloaded = Attempt.objects.get(pk=att.pk)
    assert reloaded.state == AttemptState.FLAGGED and reloaded.reward_entry_id is None


def test_r_c3_concurrent_first_approvals_pay_exactly_one_first_completion(monkeypatch, observer, world):
    pid, uid, a1 = _submitted(world, terminal=world.t1)
    _, _, a2 = _submitted(world, pid=pid, uid=uid, terminal=world.t2)
    pause = Pause()
    original = review.rewards._claim_first_completion

    def wrapped(**kw):
        won = original(**kw)
        pause.stop()
        return won

    monkeypatch.setattr(review.rewards, "_claim_first_completion", wrapped)
    results = _run(
        pause,
        lambda: review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=a1.ref,
            decision="APPROVE",
            expected_version=a1.version,
            correlation_id=uuid.uuid4(),
        ),
        lambda: review.review_attempt(
            actor_id=world.admin.pk,
            attempt_ref=a2.ref,
            decision="APPROVE",
            expected_version=a2.version,
            correlation_id=uuid.uuid4(),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="participant balance lock on concurrent approvals",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert FirstCompletion.objects.filter(participant_id=pid).count() == 1
    assert LedgerEntry.objects.filter(source_type="quest_first", source_id=str(pid)).count() == 1


def test_r_c4_force_settle_and_review_decision_serialize_cleanly(monkeypatch, observer, world):
    _, _, att = _submitted(world)
    committed(
        lambda: flags.flag_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            observation="PHONE",
            reason="Flagged",
            correlation_id=uuid.uuid4(),
        )
    )
    att.refresh_from_db()
    pause = Pause()
    original = review._resolve_open_flags

    def wrapped(*a, **k):
        out = original(*a, **k)
        pause.stop()
        return out

    monkeypatch.setattr(review, "_resolve_open_flags", wrapped)
    results = _run(
        pause,
        lambda: review.force_settle(
            actor_id=world.admin.pk,
            attempt_ref=att.ref,
            outcome="DENY",
            reason="Force deny",
            correlation_id=uuid.uuid4(),
        ),
        lambda: review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="attempt lock between force settle and review",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)
    assert Attempt.objects.get(pk=att.pk).state == AttemptState.REJECTED


def test_r_c5_two_reversal_filings_allow_exactly_one_request(monkeypatch, observer, world):
    _, _, att = _submitted(world)
    committed(
        lambda: review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        )
    )
    flagged = committed(
        lambda: flags.flag_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            observation="OTHER",
            reason="Post reward",
            correlation_id=uuid.uuid4(),
        )
    )
    dq = committed(
        lambda: flags.resolve_flag(
            actor_id=world.sqm.pk,
            flag_ref=flagged.flag.ref,
            resolution="DISQUALIFY",
            reason="DQ",
            correlation_id=uuid.uuid4(),
        )
    )
    due = dq.reversals_due[0]
    cm1 = committed(lambda: person(Role.COIN_MANAGER))
    cm2 = committed(lambda: person(Role.COIN_MANAGER))

    pause = Pause()
    original = corrections._check_reversal_target

    def wrapped(*a, **k):
        val = original(*a, **k)
        pause.stop()
        return val

    monkeypatch.setattr(corrections, "_check_reversal_target", wrapped)
    results = _run(
        pause,
        lambda: reversal_due.file_reversal(
            actor_id=cm1.pk, due_ref=due.ref, reason="CM1 filing", correlation_id=uuid.uuid4()
        ),
        lambda: reversal_due.file_reversal(
            actor_id=cm2.pk, due_ref=due.ref, reason="CM2 filing", correlation_id=uuid.uuid4()
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="participant balance lock on reversal filing",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)


def test_r_c6_admin_finalise_and_flag_serialize_on_event_gate(monkeypatch, observer, world):
    _, _, att = _submitted(world)

    def prep_event():
        cat, _ = EventCategory.objects.get_or_create(name="Race Cat", defaults={"display_order": 99})
        RegisterableEvent.objects.filter(pk=world.event.pk).update(
            state=EventState.LIVE,
            category=cat,
            first_published_at=timezone.now(),
        )
        with transaction.atomic():
            world.registered()
        return results_service.submit(
            actor_id=world.admin.pk,
            event_id=world.event.pk,
            body={"expected_revision": 0, "placements": [], "notes": "", "reason": "No winners"},
            ctx=results_service.Context(correlation_id=uuid.uuid4()),
        )

    committed(prep_event)
    assert RegisterableEvent.objects.get(pk=world.event.pk).state == EventState.RESULTS_PENDING

    pause = Pause()
    original = flags.event_blockers.lock_gate_for_creation

    def wrapped(event_id):
        val = original(event_id)
        pause.stop()
        return val

    monkeypatch.setattr(flags.event_blockers, "lock_gate_for_creation", wrapped)
    results = _run(
        pause,
        lambda: flags.flag_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            observation="PHONE",
            reason="Flag during finalise",
            correlation_id=uuid.uuid4(),
        ),
        lambda: results_service.finalise(
            actor_id=world.admin.pk,
            event_id=world.event.pk,
            body={"expected_revision": 1, "expected_reward": 0, "reason": "Finalise"},
            ctx=results_service.Context(correlation_id=uuid.uuid4()),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="event gate lock between flag creation and event finalise",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 400)
    assert "blockers" in results["second_errors"]
    assert RegisterableEvent.objects.get(pk=world.event.pk).state == EventState.RESULTS_PENDING


def test_r_c7_approval_while_participant_is_suspended_refuses_cleanly(monkeypatch, observer, world):
    pid, _, att = _submitted(world)
    pause = Pause()
    original = staff_accounts.guard_last_active_admin

    def wrapped(target):
        val = original(target)
        pause.stop()
        return val

    monkeypatch.setattr(staff_accounts, "guard_last_active_admin", wrapped)
    results = _run(
        pause,
        lambda: staff_accounts.suspend(
            pid, reason="Suspended during review", actor=world.admin, source_address=None
        ),
        lambda: review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="participant account row lock between suspend and approval",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)
    assert Attempt.objects.get(pk=att.pk).reward_entry_id is None


def test_r_c8_two_resolutions_of_one_flag_write_one_resolution(monkeypatch, observer, world):
    _, _, att = _submitted(world)
    committed(
        lambda: review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        )
    )
    flagged = committed(
        lambda: flags.flag_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            observation="PHONE",
            reason="Post reward",
            correlation_id=uuid.uuid4(),
        )
    )
    pause = Pause()
    original = flags.attempts.bump_version

    def wrapped(a, *ar, **kw):
        out = original(a, *ar, **kw)
        pause.stop()
        return out

    monkeypatch.setattr(flags.attempts, "bump_version", wrapped)
    results = _run(
        pause,
        lambda: flags.resolve_flag(
            actor_id=world.sqm.pk,
            flag_ref=flagged.flag.ref,
            resolution="DISMISS",
            reason="Dismiss first",
            correlation_id=uuid.uuid4(),
        ),
        lambda: flags.resolve_flag(
            actor_id=world.admin.pk,
            flag_ref=flagged.flag.ref,
            resolution="DISQUALIFY",
            reason="Second resolve",
            correlation_id=uuid.uuid4(),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="attempt/flag lock on concurrent resolutions",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)
    assert FlagResolution.objects.filter(flag=flagged.flag).count() == 1
    assert Attempt.objects.get(pk=att.pk).state == AttemptState.REWARDED


def test_r_c9_disqualify_resolution_vs_approval_time_flag_resolution_serialize(monkeypatch, observer, world):
    _, _, att = _submitted(world)
    flagged = committed(
        lambda: flags.flag_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            observation="PHONE",
            reason="Open flag",
            correlation_id=uuid.uuid4(),
        )
    )
    att.refresh_from_db()
    pause = Pause()
    original = review._resolve_open_flags

    def wrapped(*a, **k):
        out = original(*a, **k)
        pause.stop()
        return out

    monkeypatch.setattr(review, "_resolve_open_flags", wrapped)
    results = _run(
        pause,
        lambda: review.review_attempt(
            actor_id=world.sqm.pk,
            attempt_ref=att.ref,
            decision="APPROVE",
            expected_version=att.version,
            correlation_id=uuid.uuid4(),
        ),
        lambda: flags.resolve_flag(
            actor_id=world.admin.pk,
            flag_ref=flagged.flag.ref,
            resolution="DISQUALIFY",
            reason="Resolve raced approval",
            correlation_id=uuid.uuid4(),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="attempt lock between approval and flag resolve",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)
    assert FlagResolution.objects.filter(flag=flagged.flag).count() == 1
    assert Attempt.objects.get(pk=att.pk).state == AttemptState.REWARDED
