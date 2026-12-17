# ruff: noqa: S101, S105
"""The purge under concurrency, on real worker connections that commit (4.15b plan R-1 to R-18, the subset
listed in the slice record). It must run LAST, and `conftest.py` puts it there whatever the file order: a
purge is irreversible, so the purged rows and the completed runs it leaves would refuse the reconciliation
reopen that other race files need.

Synthetic data only. Each test limits the purge to the accounts it made (`service.in_scope` is narrowed)."""

from __future__ import annotations

import hashlib
import os
import threading
import uuid
from datetime import date, timedelta

import pytest
from django.db import connections, transaction
from django.utils import timezone

from apps.accommodation import purge_hooks as accommodation_hooks
from apps.accounts.models import Account, AccountState
from apps.accounts.services import approval, profile
from apps.accounts.storage import private_storage
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.festival.models import PlatformSettings
from apps.files.models import FilePurpose
from apps.privacy import engine, export, gates, service
from apps.privacy.models import Attestation, PurgeRun
from tests.ledger.helpers import make_participant
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [pytest.mark.django_db, pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")]
REASON = "Synthetic purge for the race test"
MINE: list[int] = []


@pytest.fixture(autouse=True)
def _world(monkeypatch, settings, observer):  # `observer` first: the test database must be set up
    settings.PRIVACY_PURGE_ENABLED = True
    MINE.clear()
    # Race files run earlier leave committed StoredFile rows whose directories were in their own temporary
    # media root; a purge refuses to run while the directory of any stored purpose is missing.
    for folder in ("id-documents", *FilePurpose.values):
        os.makedirs(private_storage().path(folder), exist_ok=True)
    closed = timezone.now() - timedelta(days=90)
    monkeypatch.setattr(gates, "closed_at", lambda lock=False: closed)
    monkeypatch.setattr(accommodation_hooks, "retention_pending", lambda today: 0)
    monkeypatch.setattr(service, "in_scope", lambda run: export.population().filter(pk__in=MINE))
    monkeypatch.setattr(service, "queue_purge", lambda run_id: None)
    fields = ("festival_start_date", "festival_end_date", "personal_data_retention_days")
    before = committed(lambda: PlatformSettings.objects.values(*fields).get(pk=1))
    committed(
        lambda: PlatformSettings.objects.filter(pk=1).update(
            festival_start_date=date(2020, 1, 1),
            festival_end_date=date(2020, 1, 2),
            personal_data_retention_days=30,
        )
    )
    yield
    committed(lambda: PlatformSettings.objects.filter(pk=1).update(**before))

    def end_active_runs():
        # One run may be active at a time, so each test ends the run it left (PURGING included).
        for run in PurgeRun.objects.filter(state__in=("EXPORTED", "COOLING_OFF", "PURGING", "HALTED")):
            PurgeRun.objects.filter(pk=run.pk).update(
                state="CLOSED_INCOMPLETE", ended_by_id=run.created_by_id, ended_at=timezone.now()
            )

    committed(end_active_runs)


def _people(count: int = 1) -> list[int]:
    ids = [committed(lambda: make_participant().pk) for _ in range(count)]
    MINE.extend(ids)
    return ids


def _attest(admin_pk: int, run_ref: str = "", approver: int | None = None) -> None:
    def make():
        for kind, reference in (
            ("SD92_NO_INSTITUTIONAL_HOLD", ""),
            ("INSTITUTIONAL_PURGE_APPROVAL", "TEST-REFERENCE"),
        ):
            Attestation.objects.create(
                kind=kind,
                actor_id=approver if reference and approver else admin_pk,
                reason=REASON,
                approval_reference=reference,
                run_ref=run_ref,
                correlation_id=uuid.uuid4(),
            )

    committed(make)


def _run(state: str, **fields) -> tuple[PurgeRun, int, int]:
    """A committed run in `state`, its starter and a second Admin."""
    starter, other = active_admin(), active_admin()
    _attest(starter)
    now = timezone.now()

    def take():
        data, rows = export.build(run_ref="PG-RACE", snapshot_at=now, max_account_id=max(MINE))
        return export.write(data), data, rows

    name, data, rows = committed(take)
    values = {
        "ref": "PG-" + uuid.uuid4().hex[:8].upper().translate(str.maketrans("ILOU", "0000")),
        "state": state,
        "snapshot_max_account_id": max(MINE),
        "reason": REASON,
        "created_by_id": starter,
        "correlation_id": uuid.uuid4(),
        "export_name": name,
        "export_sha256": hashlib.sha256(data).hexdigest(),
        "export_bytes": len(data),
        "export_rows": rows,
        "export_snapshot_at": now,
        "export_expires_at": now + timedelta(days=30),
        "started_by_id": starter,
        "started_at": now,
        "purge_not_before": now,
        "purge_begun_at": now if state == "PURGING" else None,
        "heartbeat_at": now,
        "retention_days_at_start": 30,
        **fields,
    }
    _attest(starter, values["ref"], approver=other)  # first: the database asks for it (decision 35)
    run = committed(lambda: PurgeRun.objects.create(**values))
    return run, starter, other


def _state(run) -> str:
    return committed(lambda: PurgeRun.objects.get(pk=run.pk).state)


def _purged(pk: int) -> bool:
    return committed(lambda: Account.objects.get(pk=pk).personal_data_purged_at is not None)


def _batches(run) -> int:
    return committed(lambda: AuditLog.objects.filter(action="privacy.purge_batch", target_id=run.ref).count())


def _batch(run):
    return lambda: engine.run_batch(run.pk)


def test_r1_purge_first_then_a_profile_change_is_refused(monkeypatch, observer):
    (pk,) = _people()
    run, _, _ = _run("PURGING")
    stale = committed(lambda: Account.objects.get(pk=pk))
    results = pause_race(
        monkeypatch,
        observer,
        _batch(run),
        lambda: profile.update_profile(stale, {"mobile": "9800000002"}, source_address=None),
        owner=engine,
        name="_purge_one",
    )
    assert results["second"][:2] == ("refused", 409)
    assert committed(lambda: Account.objects.get(pk=pk).mobile) == ""


def test_r1_a_locked_account_is_skipped_not_waited_for(monkeypatch, observer):
    (pk,) = _people()
    run, _, _ = _run("PURGING")

    def holder():
        with transaction.atomic():
            Account.objects.select_for_update().get(pk=pk)
            after_lock()

    box = type("Box", (), {"after_lock": staticmethod(lambda: None)})
    after_lock = lambda: box.after_lock()  # noqa: E731
    results = pause_race(
        monkeypatch, observer, holder, _batch(run), owner=box, name="after_lock", second_blocks=False
    )
    assert results["second"] == ("ok", engine.MORE)
    assert not _purged(pk) and _batches(run) == 0


def test_r5_two_creates_at_once_make_one_run(monkeypatch):
    _people()
    monkeypatch.setattr(service, "_require_no_blockers", lambda: None)
    admin, _ = active_admin(), active_admin()
    _attest(admin)
    start, results = threading.Barrier(2), []

    def create(n):
        try:
            start.wait(10)
            run, _ = service.create(
                actor_id=admin, reason=REASON, key=f"race-create-{n}-key", correlation_id=uuid.uuid4()
            )
            results.append("created")
        except ApiError as refused:
            results.append(refused.extra["detail_code"])
        finally:
            connections.close_all()

    threads = [threading.Thread(target=create, args=(n,)) for n in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert sorted(results) == ["RUN_ACTIVE", "created"]
    active = committed(lambda: PurgeRun.objects.filter(state="EXPORTED").count())
    assert active == 1


def test_r6_two_workers_purge_each_account_once(monkeypatch, observer):
    (pk,) = _people()
    run, _, _ = _run("PURGING")
    pause_race(monkeypatch, observer, _batch(run), _batch(run), owner=engine, name="_purge_one")
    assert _purged(pk) and _batches(run) == 1


def test_r11_halt_waits_for_the_batch_and_no_later_batch_commits(monkeypatch, observer):
    first_pk, second_pk = _people(2)
    monkeypatch.setattr(engine, "BATCH_SIZE", 1)
    run, _, other = _run("PURGING")
    pause_race(
        monkeypatch,
        observer,
        _batch(run),
        lambda: service.halt(actor_id=other, ref=run.ref, reason=REASON),
        owner=engine,
        name="_purge_one",
    )
    assert _state(run) == "HALTED"
    assert committed(_batch(run)) == engine.STOP
    assert _purged(first_pk) and not _purged(second_pk)


def test_r12_two_resumes_move_the_run_once(monkeypatch, observer):
    _people()
    run, starter, other = _run(
        "HALTED", purge_begun_at=timezone.now(), halted_at=timezone.now(), halt_cause="ADMIN"
    )
    monkeypatch.setattr(Account, "check_password", lambda self, raw: True)  # not what this race is about
    resume = lambda: service.resume(actor_id=other, ref=run.ref, reason=REASON, password="x").state  # noqa: E731, S106
    results = pause_race(monkeypatch, observer, resume, resume, owner=service, name="queue_purge")
    assert results["first"] == ("ok", "PURGING") and results["second"] == ("ok", "PURGING")
    count = committed(
        lambda: AuditLog.objects.filter(action="privacy.purge_resumed", target_id=run.ref).count()
    )
    assert count == 1
    committed(lambda: service.halt(actor_id=starter, ref=run.ref, reason=REASON))


def test_r13_a_cancel_that_holds_the_run_beats_the_begin(monkeypatch, observer):
    (pk,) = _people()
    run, _, other = _run("COOLING_OFF")
    results = pause_race(
        monkeypatch,
        observer,
        lambda: service.cancel(actor_id=other, ref=run.ref, reason=REASON).state,
        lambda: engine.begin_due(),
        owner=service,
        name="_delete_export",
    )
    assert results["second"] == ("ok", 0)
    assert _state(run) == "CANCELLED" and not _purged(pk)


def test_r14_a_decision_after_the_purge_writes_nothing(monkeypatch, observer):
    (pk,) = _people()
    committed(
        lambda: Account.objects.filter(pk=pk).update(
            participant_type="EXTERNAL",
            institution_name="Synthetic Institute",
            city="Synthetic City",
            state=AccountState.PENDING_APPROVAL,
            unique_user_id=None,
        )
    )
    run, starter, _ = _run("PURGING")
    decide = lambda: approval.decide(  # noqa: E731
        pk, approve=False, reason=REASON, admin=Account.objects.get(pk=starter), source_address=None
    )
    results = pause_race(monkeypatch, observer, _batch(run), decide, owner=engine, name="_purge_one")
    assert results["second"][:2] == ("refused", 409)
    assert committed(lambda: Account.objects.get(pk=pk).approval_reason) == ""


def test_m1_a_change_committed_after_the_export_snapshot_is_not_purged():
    """Saved before the snapshot, committed after it: the export holds the old value, the timestamp says
    nothing changed, and only the comparison with the file keeps the person from being purged."""
    (pk,) = _people()
    written, release = threading.Event(), threading.Event()

    def writer():
        try:
            with transaction.atomic():
                Account.objects.filter(pk=pk).update(mobile="9800000007", updated_at=timezone.now())
                written.set()
                release.wait(30)
        finally:
            connections.close_all()

    thread = threading.Thread(target=writer)
    thread.start()
    assert written.wait(30)
    try:
        run, _, _ = _run("PURGING")
    finally:
        release.set()
        thread.join(30)
    assert committed(lambda: Account.objects.get(pk=pk).updated_at) < run.export_snapshot_at
    assert committed(_batch(run)) == engine.MORE
    assert not _purged(pk) and _batches(run) == 0
