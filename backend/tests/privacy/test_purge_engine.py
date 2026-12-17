# ruff: noqa: F811  (the `ready` fixture is imported from the export-flow tests)
"""4.15b3: start and the cooling-off, batches, halt, resume, close, FINALISE. Synthetic data only."""

from __future__ import annotations

import os
import time
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Account, AccountSession, AccountState, Role
from apps.accounts.storage import private_storage
from apps.audit.models import AuditLog
from apps.idempotency import records
from apps.idempotency.models import IdempotencyRecord
from apps.notifications.models import EmailLog
from apps.privacy import engine, service
from apps.privacy.models import PurgeRun
from tests.access.helpers import signed_in
from tests.accounts.auth_api import PASSWORD
from tests.privacy.helpers import person
from tests.privacy.test_export_flow import BASE, REASON, code_of, made, ready, state_for  # noqa: F401

pytestmark = pytest.mark.django_db


def start_body(run, count, password=PASSWORD):
    return {"confirmation": f"PURGE {run.ref}", "expected_participants": count, "password": password}


def started(ready, people: int = 1):
    subjects = [person() for _ in range(people)]
    api, run = made(ready)
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, people))
    assert answer.status_code == 202, answer.content
    run.refresh_from_db()
    return api, run, subjects


def begin(run) -> PurgeRun:
    assert engine.begin_due(now=run.purge_not_before) == 1
    run.refresh_from_db()
    return run


def drain(run) -> PurgeRun:
    for _ in range(50):
        if engine.run_batch(run.pk) == engine.STOP:
            break
    run.refresh_from_db()
    return run


def purged_ids() -> list[int]:
    return sorted(Account.objects.filter(personal_data_purged_at__isnull=False).values_list("pk", flat=True))


# --- start and the cooling-off ------------------------------------------------------------------------------


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_start_purges_nothing_and_waits_24_hours(ready):
    api, run, subjects = started(ready)
    assert run.state == "COOLING_OFF"
    assert run.purge_not_before - run.started_at == timedelta(hours=24)
    assert engine.begin_due(now=run.purge_not_before - timedelta(seconds=1)) == 0
    assert engine.run_batch(run.pk) == engine.STOP
    assert purged_ids() == []


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"password": "wrong password here"}, 403, "PASSWORD_INVALID"),
        ({"confirmation": "PURGE"}, 400, "CONFIRMATION_MISMATCH"),
        ({"expected_participants": 7}, 409, "STALE_COUNT"),
    ],
)
def test_start_refusals_write_nothing(ready, change, status, code):
    person()
    api, run = made(ready)
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1) | change)
    assert answer.status_code == status and code_of(answer) == code
    run.refresh_from_db()
    assert run.state == "EXPORTED"
    assert not AuditLog.objects.filter(action="privacy.purge_started").exists()


def test_start_needs_another_admin_and_a_current_export(ready):
    subject = person()
    api, run = made(ready)
    Account.objects.filter(pk=ready[1].pk).update(state=AccountState.SUSPENDED)
    assert code_of(api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1))) == "NO_OTHER_ADMIN"
    Account.objects.filter(pk=ready[1].pk).update(state=AccountState.ACTIVE)
    Account.objects.filter(pk=subject.pk).update(updated_at=timezone.now())
    assert code_of(api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1))) == "EXPORT_STALE"


def test_the_other_admin_can_cancel_during_the_wait(ready):
    _, run, _ = started(ready)
    other = signed_in(ready[1])
    answer = other.post(f"{BASE}/purge-runs/{run.ref}/cancel", {"reason": "Stopping this in the test"})
    assert answer.json()["run"]["state"] == "CANCELLED"
    assert engine.begin_due(now=run.purge_not_before) == 0


def test_the_switch_off_at_the_end_of_the_wait_halts(ready, settings):
    _, run, _ = started(ready)
    settings.PRIVACY_PURGE_ENABLED = False
    assert engine.begin_due(now=run.purge_not_before) == 0
    run.refresh_from_db()
    assert (run.state, run.halt_cause, run.halt_code) == ("HALTED", "GATE", "PURGE_DISABLED")


# --- the batches --------------------------------------------------------------------------------------------


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_purge_runs_in_batches_and_completes(ready, monkeypatch):
    monkeypatch.setattr(engine, "BATCH_SIZE", 2)
    _, run, subjects = started(ready, people=5)
    AccountSession.objects.all().count()
    run = drain(begin(run))
    assert run.state == "COMPLETED" and run.purged_count == 5
    assert purged_ids() == sorted(s.pk for s in subjects)
    batches = AuditLog.objects.filter(action="privacy.purge_batch")
    assert batches.count() == 3
    assert {row.correlation_id for row in batches} == {run.correlation_id}
    assert sorted(i for row in batches for i in row.metadata["account_ids"]) == purged_ids()
    assert AuditLog.objects.filter(action="privacy.purge_completed").count() == 1
    assert Account.objects.filter(role=Role.ADMIN, personal_data_purged_at__isnull=False).count() == 0


def test_a_failed_audit_insert_rolls_the_whole_batch_back(ready, monkeypatch):
    _, run, _ = started(ready, people=2)
    run = begin(run)
    real = service.record_step

    def fail(action, *args, **kwargs):
        if str(action) == "privacy.purge_batch":
            raise RuntimeError("forced")
        return real(action, *args, **kwargs)

    monkeypatch.setattr(service, "record_step", fail)
    with pytest.raises(RuntimeError):
        engine.run_batch(run.pk)
    run.refresh_from_db()
    assert (run.cursor, run.purged_count) == (0, 0) and purged_ids() == []
    monkeypatch.setattr(service, "record_step", real)
    assert drain(run).state == "COMPLETED"


def test_a_stalled_run_is_queued_again_and_a_halted_one_is_not(ready, monkeypatch):
    _, run, _ = started(ready)
    run = begin(run)
    queued = []
    monkeypatch.setattr(service, "queue_purge", queued.append)
    assert engine.resume_stalled(now=run.heartbeat_at + timedelta(minutes=9)) == 0
    assert engine.resume_stalled(now=run.heartbeat_at + timedelta(minutes=11)) == 1
    assert queued == [run.pk]
    service.halt(actor_id=ready[0].pk, ref=run.ref, reason="Halted in this test")
    assert engine.resume_stalled(now=run.heartbeat_at + timedelta(minutes=11)) == 0
    assert engine.run_batch(run.pk) == engine.STOP and purged_ids() == []


def test_only_the_other_admin_resumes(ready, monkeypatch):
    monkeypatch.setattr(engine, "BATCH_SIZE", 1)
    api, run, subjects = started(ready, people=2)
    run = begin(run)
    engine.run_batch(run.pk)
    halted = api.post(f"{BASE}/purge-runs/{run.ref}/halt", {"reason": "Halted in this test"})
    assert halted.json()["run"]["state"] == "HALTED"
    assert engine.run_batch(run.pk) == engine.STOP and len(purged_ids()) == 1
    body = {"reason": "Resumed in this test"}
    refused = api.post(f"{BASE}/purge-runs/{run.ref}/resume", body | {"password": PASSWORD})
    assert code_of(refused) == "RESUME_NEEDS_OTHER_ADMIN"
    answer = signed_in(ready[1]).post(f"{BASE}/purge-runs/{run.ref}/resume", body | {"password": PASSWORD})
    assert answer.json()["run"]["state"] == "PURGING"
    assert drain(run).state == "COMPLETED" and len(purged_ids()) == 2


def test_a_run_halted_before_it_began_waits_again_after_resume(ready):
    api, run, _ = started(ready)
    api.post(f"{BASE}/purge-runs/{run.ref}/halt", {"reason": "Halted in this test"})
    before = run.purge_not_before
    body = {"reason": "Resumed in this test", "password": PASSWORD}
    signed_in(ready[1]).post(f"{BASE}/purge-runs/{run.ref}/resume", body)
    run.refresh_from_db()
    assert run.state == "COOLING_OFF" and run.purge_not_before > before


def test_a_closed_run_stays_incomplete_and_a_new_one_may_follow(ready):
    api, run, _ = started(ready)
    api.post(f"{BASE}/purge-runs/{run.ref}/halt", {"reason": "Halted in this test"})
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/close", {"reason": "Closing it in this test"})
    assert answer.json()["run"]["state"] == "CLOSED_INCOMPLETE"
    state_for(None, ready[0])  # a new run needs statements given since the last one
    assert (
        api.post(f"{BASE}/purge-runs", {"reason": REASON}, HTTP_IDEMPOTENCY_KEY="create-key-0009").status_code
        == 201
    )


@pytest.mark.parametrize(
    ("break_it", "cause", "code"),
    [
        (lambda s, p: setattr(s, "PRIVACY_PURGE_ENABLED", False), "GATE", "PURGE_DISABLED"),
        (
            lambda s, p: p[0].__class__.objects.filter(pk=p[0].pk).update(state="SUSPENDED"),
            "STARTER_INACTIVE",
            "STARTER_INACTIVE",
        ),
    ],
)
def test_a_gate_that_closes_mid_run_halts_the_next_batch(ready, settings, break_it, cause, code):
    _, run, _ = started(ready)
    run = begin(run)
    break_it(settings, ready)
    assert engine.run_batch(run.pk) == engine.STOP
    run.refresh_from_db()
    assert (run.state, run.halt_cause, run.halt_code) == ("HALTED", cause, code)
    assert purged_ids() == []


def test_blocked_people_are_skipped_and_the_run_halts_naming_them(ready, monkeypatch):
    _, run, subjects = started(ready, people=2)
    run = begin(run)
    blocked = subjects[0]
    monkeypatch.setattr(
        service,
        "blockers",
        lambda ids: {"OPEN_PAYMENT": {blocked.pk}} if blocked.pk in set(ids) else {},
    )
    run = drain(run)
    assert (run.state, run.halt_cause) == ("HALTED", "BLOCKERS")
    assert purged_ids() == [subjects[1].pk]
    assert run.skipped["blockers"][0]["participants"] == [blocked.unique_user_id]


def test_a_record_changed_after_the_export_is_not_purged(ready):
    _, run, subjects = started(ready, people=2)
    run = begin(run)
    Account.objects.filter(pk=subjects[0].pk).update(updated_at=timezone.now())
    run = drain(run)
    assert run.state == "HALTED" and purged_ids() == [subjects[1].pk]
    assert run.skipped["blockers"][0]["kind"] == "CHANGED_SINCE_EXPORT"


def test_staff_and_people_registered_after_the_snapshot_are_never_purged(ready):
    _, run, subjects = started(ready)
    late = person()
    run = drain(begin(run))
    assert run.state == "COMPLETED" and purged_ids() == [subjects[0].pk]
    assert Account.objects.get(pk=late.pk).full_name == "Synthetic Person"


# --- files, orphans, idempotency ----------------------------------------------------------------------------


def stored(name: str, *, age_hours: int = 0) -> str:
    path = private_storage().path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as out:
        out.write(b"synthetic")
    then = time.time() - age_hours * 3600
    os.utime(path, (then, then))
    return name


def there(name: str) -> bool:
    return os.path.exists(private_storage().path(name))


def doc() -> str:
    return f"id-documents/{uuid.uuid4().hex}.pdf"


def test_documents_go_with_the_account_and_old_orphans_are_swept(ready):
    mine, old, fresh, staff_ref = (
        stored(doc()),
        stored(doc(), age_hours=25),
        stored(doc()),
        stored(doc(), age_hours=25),
    )
    subject = person()
    Account.objects.filter(pk=subject.pk).update(id_document_ref=mine)
    Account.objects.filter(pk=ready[1].pk).update(id_document_ref=staff_ref)
    api, run = made(ready)
    api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1))
    run.refresh_from_db()
    records.claim(
        account_id=ready[0].pk,
        scope="other",
        key="staff-key-0001",
        request_hash="0" * 64,
        resource_ref="ref-0001",
    )
    assert drain(begin(run)).state == "COMPLETED"
    assert not there(mine) and not there(old)
    assert there(fresh) and there(staff_ref)
    assert not IdempotencyRecord.objects.filter(account_id=subject.pk).exists()


def test_no_mail_is_sent_to_a_purged_address_and_rows_are_redacted(ready):
    _, run, subjects = started(ready)
    address = subjects[0].email
    EmailLog.objects.create(
        recipient=address,
        template="announcement",
        trigger="t",
        account=subjects[0],
        correlation_id=uuid.uuid4(),
    )
    drain(begin(run))
    row = EmailLog.objects.get(account=subjects[0])
    assert (row.recipient, row.state, row.last_error) == ("[purged]", "FAILED", "[purged]")
