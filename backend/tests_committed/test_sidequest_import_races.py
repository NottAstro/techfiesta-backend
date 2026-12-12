# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text)
"""The result import under concurrency, on real worker connections that commit (plan 4.8b B.6, races R-b1,
R-b2, R-b4, R-b5; SQ-12, IC-4). Run as its own session: `pytest tests_committed`.

Each race builds its own committed world. Worker `first` pauses while it holds its locks, `second` must be seen
blocked by it, then both finish with one serial outcome and nothing deadlocks. The SideQuest clock is pinned to
Day 1, 10:00 IST.

IMPLEMENTED: R-b1 (the same file twice at once), R-b2 (two files carrying a row for one attempt), R-b4 (a manual
bind against an import of the same attempt), R-b5 (a session closed during an import), and R-b6 (a crash between
rows, then the same file again: in tests/sidequest/test_import_results.py, which needs no second connection).
NOT IMPLEMENTED: R-b3 (an import row against a proctor flag) needs 4.8c: the 4.8a attempt guard allows no
`FLAGGED` edge, so a direct SQL flag fixture cannot exist; R-b7 (against day settlement) needs 4.8d. The
`FLAGGED` match is proved on `routing.decide` in tests/sidequest.

MUTATIONS expected to fail a race (none was run when this file was written): removing the unique `(session,
sha256)` key fails R-b1 (two stored files); judging the attempt before its row lock fails R-b2 (two results);
binding without the attempt row lock fails R-b4."""

from __future__ import annotations

import io
import os
import uuid

import pytest
from django.db import transaction

from apps.sidequest import binding, clock, configuration, importing, lab, limits
from apps.sidequest.models import Attempt, ResultFile, ResultRow
from apps.sidequest.sources import ExcelSource
from tests.sidequest import xlsx_build as xb
from tests.sidequest.world import World, ist
from tests_committed.race import Pause, _run, blocked_by, committed
from tests_committed.test_sidequest_lab_races import checkin, start

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-SQ-32", "FR-SQ-52", scope="infrastructure")]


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
        from apps.sidequest.models import QuestActivity, SideQuestSettings

        QuestActivity.objects.update(active=False)  # one active Typing activity at a time
        SideQuestSettings.objects.filter(pk=1).update(lookup_limit_per_window=10000, default_daily_limit=2)
        return World(tag=uuid.uuid4().hex[:6])

    return committed(build)


def finished_attempt(world, *, terminal=None):
    """A committed participant with a finished attempt: (participant id, uid, attempt)."""

    def make():
        with transaction.atomic():
            p = world.registered()
        return p.pk, p.unique_user_id

    pid, uid = committed(make)
    cin = checkin(world, uid)
    started = committed(start(world, world.admin, cin, terminal or world.t1))
    committed(
        lambda: lab.finish_attempt(
            operator_id=world.admin.pk, attempt_ref=started.attempt.ref, correlation_id=uuid.uuid4()
        )
    )
    return pid, uid, Attempt.objects.get(ref=started.attempt.ref)


def workbook(world, uid: str, attempt, **kw) -> bytes:
    return xb.result_file(
        [
            xb.result_row(
                attempt.external_handle,
                uid,
                event=world.event.ref,
                day=1,
                number=attempt.attempt_number_for_day,
                terminal=world.t1.code,
                **kw,
            )
        ]
    )


def do_import(world, data: bytes, *, actor=None, key=None):
    return lambda: importing.run(
        ExcelSource(io.BytesIO(data)),
        session_ref=world.session.ref,
        actor_id=(actor or world.sqm).pk,
        idempotency_key=key or f"race-{uuid.uuid4().hex[:16]}",
        correlation_id=uuid.uuid4(),
    )


def pause_after_the_attempt_lock(monkeypatch):
    """Pause the importing worker right after its attempt row lock (the limit evaluation follows it)."""
    pause = Pause()
    original = limits.evaluate

    def wrapped(*a, **k):
        value = original(*a, **k)
        pause.stop()
        return value

    monkeypatch.setattr(importing.limits, "evaluate", wrapped)
    return pause


def rows_of(world):
    """The rows of this race's own session (the committed database keeps the rows of earlier races)."""
    return list(ResultRow.objects.filter(result_file__session__ref=world.session.ref))


def stored(root) -> list[str]:
    base = os.path.join(root, "SQ_RESULT")
    return sorted(os.listdir(base)) if os.path.isdir(base) else []


def test_r_b1_the_same_file_twice_at_once_is_one_import_and_one_replay(monkeypatch, observer, world, _media):
    _, uid, attempt = finished_attempt(world)
    data = workbook(world, uid, attempt)
    pause = Pause()
    original = importing.records.claim

    def wrapped(**kwargs):
        value = original(**kwargs)
        pause.stop()  # the first import holds its uncommitted ResultFile
        return value

    monkeypatch.setattr(importing.records, "claim", wrapped)
    results = _run(
        pause,
        do_import(world, data),
        do_import(world, data),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the unique (session, sha256) key",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert results["first"][1].replayed is False and results["second"][1].replayed is True
    assert ResultFile.objects.filter(session__ref=world.session.ref).count() == 1
    assert len(rows_of(world)) == 1
    assert len(stored(_media)) == 1  # the loser's bytes were removed
    assert Attempt.objects.get(pk=attempt.pk).state == "SUBMITTED"


def test_r_b2_two_files_carrying_a_row_for_one_attempt_apply_one_and_duplicate_the_other(
    monkeypatch, observer, world
):
    _, uid, attempt = finished_attempt(world)
    pause = pause_after_the_attempt_lock(monkeypatch)
    results = _run(
        pause,
        do_import(world, workbook(world, uid, attempt, accuracy=90)),
        do_import(world, workbook(world, uid, attempt, accuracy=80)),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the participant limit lock and the attempt row",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert sorted(r.outcome for r in rows_of(world)) == ["APPLIED", "DUPLICATE"]
    assert Attempt.objects.filter(result_row__isnull=False, session__ref=world.session.ref).count() == 1
    assert str(Attempt.objects.get(pk=attempt.pk).accuracy) == "90.00"  # the first result stays


def test_r_b4_a_manual_bind_and_an_import_for_one_attempt_let_exactly_one_through(
    monkeypatch, observer, world
):
    _, uid, attempt = finished_attempt(world)
    unmatched = committed(
        do_import(world, xb.result_file([xb.result_row("nobody", uid, event=world.event.ref, day=1)]))
    )
    row = unmatched.rows[0]
    assert row.outcome == "UNMATCHED"
    pause = pause_after_the_attempt_lock(monkeypatch)
    results = _run(
        pause,
        do_import(world, workbook(world, uid, attempt)),
        lambda: binding.bind_row(
            actor_id=world.sqm.pk,
            row_id=row.pk,
            attempt_ref=attempt.ref,
            reason="Typed another handle",
            correlation_id=uuid.uuid4(),
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the attempt row lock",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:3] == ("refused", 409, "DUPLICATE_SUBMISSION")  # one result per attempt
    assert Attempt.objects.get(pk=attempt.pk).state == "SUBMITTED"


def test_r_b5_a_session_closed_during_an_import_does_not_stop_it(monkeypatch, observer, world):
    _, uid, attempt = finished_attempt(world)
    _, uid2, attempt2 = finished_attempt(world, terminal=world.t2)
    data = xb.result_file(
        [
            xb.result_row(a.external_handle, u, event=world.event.ref, day=1, number=a.attempt_number_for_day)
            for a, u in ((attempt, uid), (attempt2, uid2))
        ]
    )
    pause = pause_after_the_attempt_lock(monkeypatch)
    results = _run(
        pause,
        do_import(world, data),
        lambda: configuration.close_session(
            actor=world.sqm, ref=world.session.ref, correlation_id=uuid.uuid4(), source_address=None
        ),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the session row",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert sorted(r.outcome for r in rows_of(world)) == ["APPLIED", "APPLIED"]
    from apps.sidequest.models import LabSession

    assert LabSession.objects.get(pk=world.session.pk).closed_at is not None
