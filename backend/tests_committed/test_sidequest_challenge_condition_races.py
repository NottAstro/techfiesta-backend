# ruff: noqa: S101, F811  (the fixtures of the 4.9b races are imported by name)
"""4.9c concurrency on real committed connections (plan section 11: C-3, C-4, C-7, C-8,
C-12 to C-16; C-10 is a single-connection fault test in `tests/challenges/test_conditions.py`). The
`sidequest` prefix keeps the committed rows after the suites that change the festival days.

The AUTOMATIC races switch the time window off (`judge._in_window`): a committed registration carries the
database's real time while the SideQuest clock is pinned to the festival day. The window itself is tested in
`tests/challenges/test_conditions.py`."""

from __future__ import annotations

import threading
import uuid
from pathlib import Path

import pytest
from django.db import transaction

from apps.accounts.models import Account, AccountState
from apps.challenges import (
    evidence,
    judge,
    lifecycle,
    participation,
    signals,
    submissions,
    sweep,
    verification,
    worker,
)
from apps.challenges.models import ChallengeAssignment, ChallengeConditionSignal, ChallengeEvidence
from apps.files.models import FilePurpose, StoredFile
from apps.ledger.models import LedgerEntry
from apps.sidequest import clock
from tests.content import test_content_images_fixtures as images
from tests.registrations.helpers import set_confirmed
from tests.sidequest.world import ist
from tests_committed.race import committed, pause_race
from tests_committed.test_sidequest_challenge_assignment_races import (  # noqa: F401  (fixtures)
    _media,
    _no_dispatch,
    assigned,
    world,
)

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-CHL-23", "FR-CHL-26", scope="infrastructure")]


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    """Day 1, 10:00; a thread named in `late` reads 13:00, past the completion deadline and its margin."""
    late: set[str] = set()
    monkeypatch.setattr(
        clock, "instant", lambda: ist(1, 13 if threading.current_thread().name in late else 10, 0)
    )
    monkeypatch.setattr(signals, "_dispatch", lambda registration_ids: None)
    return late


def accepted(world, **over):
    who, row = assigned(world, **over)
    committed(lambda: participation.accept(account=who, ref=row.ref, correlation_id=uuid.uuid4()))
    return who, committed(lambda: ChallengeAssignment.objects.get(pk=row.pk))


def automatic(world, monkeypatch):
    """An accepted AUTOMATIC challenge whose registration then exists, with its pending signal."""
    monkeypatch.setattr(judge, "_in_window", lambda assignment, instant: True)

    def make():
        with transaction.atomic():  # the event's current-config key is deferred to the commit
            return world.event_row()

    event = committed(make)
    who, row = accepted(
        world, verification_method="AUTOMATIC", requires_registration=True, required_event_id=event.pk
    )

    def register():
        with transaction.atomic():
            made = set_confirmed(who, event)
            signals.record_confirmations([made.pk], instant=made.confirmed_at, cause="ZERO_TOTAL")
        return ChallengeConditionSignal.objects.get(registration_id=made.pk).pk

    return who, row, committed(register)


def evidence_terms():
    return {"verification_method": "EVIDENCE_REVIEWED", "requires_evidence": True}


def state_of(row) -> tuple[str, int]:
    def read():
        rewards = LedgerEntry.objects.filter(
            source_type="challenge_assignment", source_id=str(row.pk), type="CHALLENGE_REWARD"
        )
        return ChallengeAssignment.objects.get(pk=row.pk).state, rewards.count()

    return committed(read)


def completing(actor, row, decision="COMPLETE"):
    return lambda: (
        verification.verify(
            actor=actor, ref=row.ref, decision=decision, reason="race", correlation_id=uuid.uuid4()
        ).state
    )


def uploading(who, row):
    checked = evidence.validate_parts([images.png_plain()], cap=1024 * 1024)
    return lambda: (
        submissions.submit(account=who, ref=row.ref, checked=checked, correlation_id=uuid.uuid4()).state
    )


def files_on_disk(settings) -> list[Path]:
    root = Path(settings.PRIVATE_MEDIA_ROOT)
    return [p for p in root.rglob("*") if p.is_file() and "CHALLENGE_EVIDENCE" in p.parts]


def test_c4_two_workers_on_one_signal_give_one_reward(world, monkeypatch, observer):
    _, row, signal = automatic(world, monkeypatch)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: worker.process_signal(signal),
        lambda: worker.process_signal(signal),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", "PROCESSED") and results["second"] == ("ok", "BUSY")
    assert state_of(row) == ("REWARDED", 1)


def test_c14_the_signal_worker_against_an_evaluation_gives_one_reward(world, monkeypatch, observer):
    _, row, signal = automatic(world, monkeypatch)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: worker.process_signal(signal),
        lambda: worker.evaluate(row.pk),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["second"] == ("ok", "REWARDED")
    assert state_of(row) == ("REWARDED", 1)


@pytest.mark.parametrize("sweep_first", [False, True])
def test_c3_c12_the_sweep_never_fails_a_condition_met_in_time(
    world, monkeypatch, observer, _clock, sweep_first
):
    _, row, signal = automatic(world, monkeypatch)

    def judged():
        return worker.process_signal(signal)

    _clock.add("first" if sweep_first else "second")
    first, second = (sweep.fail_due, judged) if sweep_first else (judged, sweep.fail_due)
    results = pause_race(
        monkeypatch,
        observer,
        first,
        second,
        owner=lifecycle,
        name="lock_for_update",
        second_blocks=sweep_first,
    )
    # the sweep also meets rows other tests committed, so only this assignment is asserted
    assert results["first" if sweep_first else "second"][0] == "ok"
    assert state_of(row) == ("REWARDED", 1)


def test_c7_a_withdrawal_and_a_completion_never_both_win(world, monkeypatch, observer):
    who, row = accepted(world)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: participation.reject(account=who, ref=row.ref, correlation_id=uuid.uuid4()).state,
        completing(world.sqm, row),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", "REJECTED") and results["second"][:2] == ("refused", 409)
    assert state_of(row) == ("REJECTED", 0)


def test_c13_two_reviewers_give_one_reward(world, monkeypatch, observer):
    _, row = accepted(world)
    results = pause_race(
        monkeypatch,
        observer,
        completing(world.sqm, row),
        completing(world.admin, row),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", "REWARDED") and results["second"][:2] == ("refused", 409)
    assert state_of(row) == ("REWARDED", 1)


def suspending(who):
    def suspend():
        with transaction.atomic():
            account = Account.objects.select_for_update().get(pk=who.pk)
            account.state = AccountState.SUSPENDED
            account.save(update_fields=["state"])
        return "SUSPENDED"

    return suspend


def test_c16_a_suspension_waits_for_the_completion(world, monkeypatch, observer):
    who, row = accepted(world)
    results = pause_race(
        monkeypatch,
        observer,
        completing(world.sqm, row),
        suspending(who),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", "REWARDED") and results["second"] == ("ok", "SUSPENDED")
    assert state_of(row) == ("REWARDED", 1)


def test_c16_a_completion_that_waits_for_a_suspension_is_blocked_without_an_entry(
    world, monkeypatch, observer
):
    who, row = accepted(world)
    results = pause_race(
        monkeypatch,
        observer,
        suspending(who),
        completing(world.sqm, row),
        owner=Account,
        name="save",
    )
    assert results["second"] == ("ok", "COMPLETED")
    assert state_of(row) == ("COMPLETED", 0)


def test_c15_a_double_submission_keeps_one_set_of_files(world, monkeypatch, observer, settings):
    who, row = accepted(world, **evidence_terms())
    results = pause_race(
        monkeypatch,
        observer,
        uploading(who, row),
        uploading(who, row),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", "UNDER_REVIEW") and results["second"][:2] == ("refused", 409)
    stored = committed(
        lambda: (
            ChallengeEvidence.objects.filter(assignment_id=row.pk).count(),
            StoredFile.objects.filter(purpose=FilePurpose.CHALLENGE_EVIDENCE, owner_account=who).count(),
        )
    )
    assert stored == (1, 1) and len(files_on_disk(settings)) == 1


@pytest.mark.parametrize("sweep_first", [False, True])
def test_c8_a_submission_and_the_sweep_give_exactly_one_outcome(
    world, monkeypatch, observer, settings, _clock, sweep_first
):
    who, row = accepted(world, **evidence_terms())
    _clock.add("first" if sweep_first else "second")
    upload = uploading(who, row)
    first, second = (sweep.fail_due, upload) if sweep_first else (upload, sweep.fail_due)
    results = pause_race(
        monkeypatch,
        observer,
        first,
        second,
        owner=lifecycle,
        name="lock_for_update",
        second_blocks=sweep_first,
    )
    if sweep_first:
        assert results["second"][:2] == ("refused", 409)
        assert state_of(row) == ("FAILED", 0) and files_on_disk(settings) == []
    else:
        assert results["second"][0] == "ok"
        assert state_of(row) == ("UNDER_REVIEW", 0) and len(files_on_disk(settings)) == 1
