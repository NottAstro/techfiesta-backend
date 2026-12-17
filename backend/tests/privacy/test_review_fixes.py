# ruff: noqa: F811  (the `ready` fixture is imported from the export-flow tests)
"""The 4.15b security review findings H-1, M-1 to M-3 and L-1 to L-7. Synthetic data only."""

from __future__ import annotations

import importlib
import shutil
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.identifiers import issue_unique_user_id
from apps.accounts.models import Account
from apps.accounts.storage import private_storage
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.idempotency import records
from apps.idempotency.models import IdempotencyRecord
from apps.idempotency.purge_hooks import purge_finished
from apps.notifications.models import EmailLog
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from apps.privacy import engine, gates, service, tasks
from apps.privacy.models import Attestation, PurgeRun
from tests.access.helpers import signed_in
from tests.accounts.auth_api import PASSWORD
from tests.privacy.helpers import admin, person, pseudonymise, refused_by_database
from tests.privacy.test_export_flow import BASE, REASON, code_of, create, made, ready  # noqa: F401
from tests.privacy.test_purge_engine import begin, drain, purged_ids, start_body, started

pytestmark = [pytest.mark.django_db, pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")]
NOTE = "A reason for this review test"
INSTITUTION = "INSTITUTIONAL_PURGE_APPROVAL"


def statement(api, **body):
    return api.post(f"{BASE}/attestations", {"reason": NOTE, **body})


def act(api, run, action, **body):
    return api.post(f"{BASE}/purge-runs/{run.ref}/{action}", {"reason": NOTE, **body})


def audit_rows(action: str):
    return AuditLog.objects.filter(action=action)


# --- H-1: statements are tied to a run and can be withdrawn ----------


def unbound_run(ready):
    """A run whose statements were given before it existed and none after."""
    api = signed_in(ready[0])
    assert create(api).status_code == 201
    return api, PurgeRun.objects.get()


def test_h1_a_statement_given_before_the_run_does_not_start_it(ready):
    person()
    api, run = unbound_run(ready)
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1))
    assert answer.status_code == 409 and code_of(answer) == "ATTESTATION_MISSING"
    assert code_of(api.post(f"{BASE}/purge-runs/{run.ref}/export", {})) == "INSTITUTIONAL_APPROVAL_MISSING"
    assert statement(api, run_ref=run.ref).status_code == 201
    other = signed_in(ready[1])  # the approval is another Admin's (owner decision 35)
    approved = statement(other, kind=INSTITUTION, approval_reference="TEST-REF", run_ref=run.ref)
    assert approved.status_code == 201
    assert api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1)).status_code == 202


def test_h1_the_statements_of_one_run_do_not_serve_the_next(ready):
    person()
    api, run = made(ready)
    assert act(api, run, "cancel").status_code == 200
    answer = create(api, key="create-key-0002")
    assert answer.status_code == 409 and code_of(answer) == "ATTESTATION_MISSING"


@pytest.mark.parametrize(
    ("kind", "code"),
    [("SD92_NO_INSTITUTIONAL_HOLD", "ATTESTATION_MISSING"), (INSTITUTION, "INSTITUTIONAL_APPROVAL_MISSING")],
)
def test_h1_a_withdrawn_statement_halts_the_next_batch_and_the_latest_wins(ready, kind, code):
    api, run, _ = started(ready)
    run = begin(run)
    assert statement(api, kind="REVOCATION", revokes=kind, run_ref=run.ref).status_code == 201
    assert engine.run_batch(run.pk) == engine.STOP
    run.refresh_from_db()
    assert (run.state, run.halt_code) == ("HALTED", code) and purged_ids() == []
    again = {"kind": kind, "run_ref": run.ref}
    if kind == INSTITUTION:
        again["approval_reference"] = "TEST-REF"
    assert statement(signed_in(ready[1]), **again).status_code == 201  # not the starter (decision 35)
    resumed = act(signed_in(ready[1]), run, "resume", password=PASSWORD)
    assert resumed.status_code == 200, resumed.content
    assert drain(run).state == "COMPLETED"


def test_h1_a_general_withdrawal_counts_against_a_run(ready):
    person()
    api, run = made(ready)
    assert statement(api, kind="REVOCATION", revokes=INSTITUTION).status_code == 201
    assert code_of(api.post(f"{BASE}/purge-runs/{run.ref}/export", {})) == "INSTITUTIONAL_APPROVAL_MISSING"
    assert audit_rows("privacy.attestation_revoked").count() == 1


def test_h1_statement_requests_are_bounded_and_rows_stay_append_only(ready):
    api = signed_in(ready[0])
    assert statement(api, kind="REVOCATION").status_code == 400
    assert statement(api, kind="REVOCATION", revokes="REVOCATION").status_code == 400
    assert statement(api, revokes=INSTITUTION).status_code == 400
    assert statement(api, run_ref="PG-00000000").status_code == 404
    row = Attestation.objects.first()
    assert refused_by_database("DELETE FROM privacy_attestation WHERE id = %s", [row.pk])


# --- M-1: what was not exported is not purged ----------


def test_m1_a_change_the_timestamp_does_not_show_is_not_purged(ready):
    api, run, subjects = started(ready, people=2)
    changed = subjects[0]
    Account.objects.filter(pk=changed.pk).update(mobile="9800000009")  # updated_at untouched
    run = drain(begin(run))
    assert changed.pk not in purged_ids() and subjects[1].pk in purged_ids()
    assert run.state == "HALTED" and run.halt_cause == "BLOCKERS"
    assert run.skipped["blockers"][0]["kind"] == "CHANGED_SINCE_EXPORT"


def test_m1_issuing_a_unique_user_id_touches_the_account(ready):
    found = person()
    Account.objects.filter(pk=found.pk).update(unique_user_id=None, state="PENDING_APPROVAL")
    before = Account.objects.get(pk=found.pk)
    with transaction.atomic():
        issue_unique_user_id(before)
    assert Account.objects.get(pk=found.pk).updated_at > before.updated_at


# --- M-2: resume needs the password; no purge without a usable export ----------


def test_m2_resume_needs_the_password(ready):
    api, run, _ = started(ready)
    act(api, run, "halt")
    other = signed_in(ready[1])
    assert act(other, run, "resume").status_code == 400
    wrong = act(other, run, "resume", password="not the password at all")
    assert wrong.status_code == 403 and code_of(wrong) == "PASSWORD_INVALID"
    run.refresh_from_db()
    assert run.state == "HALTED"
    assert act(other, run, "resume", password=PASSWORD).status_code == 200


def spoil(run, how: str) -> None:
    if how == "deleted":
        PurgeRun.objects.filter(pk=run.pk).update(export_deleted_at=timezone.now())
    elif how == "expired":
        PurgeRun.objects.filter(pk=run.pk).update(export_expires_at=timezone.now() - timedelta(seconds=1))
    else:
        with open(private_storage().path(run.export_name), "ab") as out:
            out.write(b"x")


@pytest.mark.parametrize("how", ["deleted", "expired", "altered"])
def test_m2_begin_halts_without_a_usable_export(ready, how):
    _, run, _ = started(ready)
    spoil(run, how)
    assert engine.begin_due(now=run.purge_not_before) == 0
    run.refresh_from_db()
    assert (run.state, run.halt_cause) == ("HALTED", "NO_EXPORT")


@pytest.mark.parametrize("how", ["deleted", "expired", "altered"])
def test_m2_a_batch_and_a_resume_halt_without_a_usable_export(ready, how):
    _, run, _ = started(ready)
    run = begin(run)
    spoil(run, how)
    assert engine.run_batch(run.pk) == engine.STOP and purged_ids() == []
    run.refresh_from_db()
    assert (run.state, run.halt_cause) == ("HALTED", "NO_EXPORT")
    answer = act(signed_in(ready[1]), run, "resume", password=PASSWORD)
    assert answer.status_code == 409 and code_of(answer) == "NO_EXPORT"
    run.refresh_from_db()
    assert run.state == "HALTED"


# --- M-3: storage is checked first, and repeated failures halt ----------


def test_m3_a_missing_storage_root_writes_nothing_and_halts_after_repeats(ready, settings, tmp_path):
    api, run, _ = started(ready)
    run = begin(run)
    real = settings.PRIVATE_MEDIA_ROOT
    export_copy = tmp_path / "root" / "privacy-exports"
    shutil.copytree(f"{real}/privacy-exports", export_copy)
    stored = private_storage()
    assert stored.exists(run.export_name)
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "root")
    Account.objects.filter(pk=ready[1].pk).update(id_document_ref=f"id-documents/{uuid.uuid4().hex}.pdf")
    EmailLog.objects.all().delete()
    for attempt in range(1, engine.MAX_BATCH_ERRORS + 1):
        assert tasks.run_purge(run.pk) == "ERROR"
        run.refresh_from_db()
        assert run.error_count == attempt and purged_ids() == [] and run.cursor == 0
    assert (run.state, run.halt_cause) == ("HALTED", "BATCH_ERRORS")
    assert EmailLog.objects.filter(purpose__startswith="HALT:").exists()


# --- L-1 to L-7 ----------


def test_l1_a_batch_halts_without_a_second_admin(ready):
    _, run, _ = started(ready)
    run = begin(run)
    Account.objects.filter(pk=ready[1].pk).update(state="SUSPENDED")
    assert engine.run_batch(run.pk) == engine.STOP and purged_ids() == []
    run.refresh_from_db()
    assert (run.state, run.halt_code) == ("HALTED", "NO_OTHER_ADMIN")


def test_l2_a_notice_to_a_purged_person_is_recorded_inert_and_does_not_fail(
    django_capture_on_commit_callbacks,
):
    gone = pseudonymise(person())
    with django_capture_on_commit_callbacks() as queued, transaction.atomic():
        row = queue_email(
            Template.EVENT_WINNER, account=gone, trigger="results.finalised", correlation_id=uuid.uuid4()
        )
    row.refresh_from_db()
    assert (row.recipient, row.state, row.last_error) == ("[purged]", "FAILED", "[purged]")
    assert queued == []


def test_l3_a_wrong_password_at_start_is_audited_and_told_to_the_other_admin(ready):
    person()
    api, run = made(ready)
    EmailLog.objects.all().delete()
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1, "not the password at all"))
    assert answer.status_code == 403
    assert audit_rows("privacy.purge_password_refused").count() == 1
    assert EmailLog.objects.filter(account=ready[1], purpose__startswith="PWFAIL:").exists()


def test_l4_halt_resume_and_close_record_the_source_address(ready):
    api, run, _ = started(ready)
    act(api, run, "halt")
    act(signed_in(ready[1]), run, "resume", password=PASSWORD)
    act(api, run, "halt")
    act(api, run, "close")
    for action in ("privacy.purge_halted", "privacy.purge_resumed", "privacy.purge_closed"):
        assert all(row.source_address for row in audit_rows(action)), action


@pytest.mark.parametrize("kind", [["SD92_NO_INSTITUTIONAL_HOLD"], {"a": 1}, 7, None])
def test_l5_a_kind_that_is_not_text_is_a_400(ready, kind):
    assert statement(signed_in(ready[0]), kind=kind).status_code == 400


def replay_row(owner, key: str, *, hours_old: int = 0, completed: bool = True) -> None:
    row = IdempotencyRecord.objects.create(
        account=owner,
        scope="other",
        key=key,
        request_hash="0" * 64,
        state="IN_PROGRESS",
        resource_ref="ref-0001",
        created_at=timezone.now() - timedelta(hours=hours_old),
    )
    if completed:
        records.complete(row, status_code=201, response={"ref": "ref-0001"})


def test_l6_finalise_keeps_a_recent_staff_record(ready):
    subject = person()
    staff = admin()
    api, run = made(ready)
    api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1))
    run.refresh_from_db()
    run = begin(run)
    replay_row(subject, "person-key-0001")
    replay_row(staff, "staff-key-new-01")
    replay_row(staff, "staff-key-old-01", hours_old=25)
    assert drain(run).state == "COMPLETED"
    assert list(IdempotencyRecord.objects.filter(scope="other").values_list("key", flat=True)) == [
        "staff-key-new-01"
    ]


def test_r1_finalise_never_deletes_a_request_in_progress_or_a_live_participants_replay():
    gone, live, staff = pseudonymise(person()), person(), admin()
    replay_row(gone, "gone-key-00001", completed=False)
    replay_row(live, "live-key-00001")
    replay_row(staff, "staff-open-0001", hours_old=25, completed=False)
    replay_row(staff, "staff-done-0001", hours_old=25)
    purge_finished(older_than=timezone.now() - timedelta(hours=24))
    assert sorted(IdempotencyRecord.objects.values_list("key", flat=True)) == [
        "live-key-00001",
        "staff-open-0001",
    ]


@pytest.mark.parametrize("kind", ["SD92_NO_INSTITUTIONAL_HOLD", INSTITUTION])
def test_r2_a_statement_older_than_the_close_out_does_not_count(ready, monkeypatch, kind):
    closed = timezone.now() + timedelta(seconds=1)  # closed after the statements of `ready`
    monkeypatch.setattr(gates, "closed_at", lambda lock=False: closed)
    ident = "G-11" if kind == INSTITUTION else "G-8"

    def met() -> bool:
        return next(g.ok for g in gates.evaluate("create", actor_id=ready[0].pk) if g.id == ident)

    assert PurgeRun.objects.count() == 0 and met() is False
    Attestation.objects.create(
        kind=kind,
        actor=ready[0],
        reason=NOTE,
        approval_reference="TEST-REF",
        correlation_id=uuid.uuid4(),
        created_at=closed + timedelta(seconds=1),
    )
    assert met() is True


def test_r4_the_review_migration_is_not_unapplied_while_rows_exist(ready):
    migration = importlib.import_module("apps.privacy.migrations.0002_review_fixes").Migration
    reverse = migration.operations[-1].reverse_code  # last in the list, so first in reverse
    with pytest.raises(RuntimeError, match="holds rows"):
        reverse(None, SimpleNamespace(connection=connection))


def test_l7_an_earlier_unrecognised_document_is_reported(ready):
    subject = person()
    with transaction.atomic():
        audit.record(
            AuditAction.APPROVAL_REQUESTED,
            actor=audit.SYSTEM,
            correlation_id=uuid.uuid4(),
            participant=subject,
            target=("account", str(subject.pk)),
            metadata={"previous_document": "../not-a-generated-name"},
        )
    assert service.blockers([subject.pk]).get("UNRECOGNISED_FILE_NAME") == {subject.pk}
