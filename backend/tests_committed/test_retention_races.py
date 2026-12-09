# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""The retention jobs under concurrency, on real worker connections that commit (plan 4.15a section 6.3;
NFR-PRIV-3, SD-90, SD-92). Run as its own session: `pytest tests_committed`.

1. The SD-90 job against `update_profile` on the same field, with a due unconsumed row, in both orders. The
   job is paused by the hook `retention.after_pending_rows_locked`, between its account lock (G1) and
   the delete.
   MUTATION CHECK (finding 6): remove the G1 account lock from `_delete_pending_of`. Then `update_profile`
   takes the account, its retire `UPDATE` waits for the row the job holds, and the job's audit insert waits
   for the account: a deadlock, so one of the two operations fails and `_run` raises.
2. The SD-90 job against `confirm_change` on a due live row, in both orders: never a 500.
3. The SD-92 job against a reapplication, in both orders.
4. Either job against another connection holding the account (`FOR UPDATE`, or the email worker's
   `FOR NO KEY UPDATE`): the job returns at once with that account skipped; the next run processes it.
5. Two concurrent runs of each job: each row or file is deleted once, with one audit row per account.

Committed rows are tidied afterwards (pending changes deleted, ID-document references cleared, queued emails
failed) so that no later test's job finds them due. Accounts and audit rows stay: they are append-only or
referenced by audit rows, and the throwaway database is shared by the session.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.utils import timezone

from apps.accounts import credentials, retention, storage
from apps.accounts.identifiers import new_unique_user_id
from apps.accounts.models import (
    Account,
    AccountState,
    OtpPurpose,
    ParticipantType,
    PendingProfileChange,
    ProfileField,
    Role,
)
from apps.accounts.services import approval, profile
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications import service
from tests.accounts.retention_helpers import PNG
from tests.db_guard import connect_guarded
from tests_committed.race import committed, pause_race

pytestmark = pytest.mark.django_db
PASSWORD = "correct horse battery staple"
CREATED: list[int] = []  # the accounts this test committed, for the tidy-up


@pytest.fixture(autouse=True)
def private_root(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    return tmp_path / "private"


@pytest.fixture(autouse=True)
def tidy(observer):
    CREATED.clear()
    yield
    ids = list(CREATED)
    if ids:
        observer.execute("SET lock_timeout = '15s'")
        observer.execute("DELETE FROM accounts_pendingprofilechange WHERE account_id = ANY(%s)", [ids])
        observer.execute("UPDATE accounts_account SET id_document_ref = '' WHERE id = ANY(%s)", [ids])
        observer.execute(
            "UPDATE notifications_emaillog SET state = 'FAILED' WHERE account_id = ANY(%s)"
            " AND state = 'PENDING'",
            [ids],
        )


@pytest.fixture(autouse=True)
def no_dispatch(monkeypatch):
    monkeypatch.setattr(service, "_dispatch", lambda email_id: None)  # no broker: rows stay PENDING


# --- committed setup -----------------------------------------------------------------------------------


def _participant() -> int:
    """An active NMIMS participant with a password; its id."""

    def make():
        person = Account.objects.create_account(
            f"race-{uuid.uuid4().hex[:10]}@example.com",
            password=PASSWORD,
            full_name="Race Student",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.NMIMS,
            state=AccountState.ACTIVE,
            unique_user_id=new_unique_user_id(),
            sap_id=f"7{secrets.randbelow(10**9):09d}",
        )
        return person.pk

    pk = committed(make)
    CREATED.append(pk)
    return pk


def _due_pending(pk: int, value: str, *, consumed: bool = False) -> int:
    """A committed pending email change created 40 days ago; its id."""

    def make():
        row = PendingProfileChange.objects.create(account_id=pk, field=ProfileField.EMAIL, new_value=value)
        PendingProfileChange.objects.filter(pk=row.pk).update(
            created_at=timezone.now() - timedelta(days=40),
            consumed_at=timezone.now() if consumed else None,
        )
        return row.pk

    return committed(make)


def _external(*, earlier: int = 0) -> tuple[int, str, list[str]]:
    """A committed `REJECTED` external account with a real stored document (and `earlier` previous ones) and a
    rejection 100 days old; its id, the current name and the earlier names."""

    def make():
        def store() -> str:
            return storage.store_id_document(
                SimpleUploadedFile("c.png", PNG, content_type="image/png"), "png"
            )

        current, previous = store(), [store() for _ in range(earlier)]
        person = Account.objects.create_account(
            f"race-{uuid.uuid4().hex[:10]}@example.com",
            password=PASSWORD,
            full_name="Race Applicant",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.EXTERNAL,
            state=AccountState.REJECTED,
            id_document_ref=current,
        )
        correlation = uuid.uuid4()
        for name in previous:
            AuditLog.objects.create(
                actor=person,
                actor_role=person.role,
                participant=person,
                target_type="account",
                target_id=str(person.pk),
                action=AuditAction.APPROVAL_REQUESTED,
                correlation_id=correlation,
                created_at=timezone.now() - timedelta(days=200),
                metadata={"reapplication": True, "previous_document": name},
            )
        AuditLog.objects.create(
            actor=None,
            actor_role="SYSTEM",
            participant=person,
            target_type="account",
            target_id=str(person.pk),
            action=AuditAction.REJECTED,
            reason="Race setup",
            correlation_id=correlation,
            created_at=timezone.now() - timedelta(days=100),
        )
        return person.pk, current, previous

    pk, current, previous = committed(make)
    CREATED.append(pk)
    return pk, current, previous


def _pending_job():
    return lambda: retention.delete_due_pending_changes()


def _documents_job():
    return lambda: retention.delete_due_id_documents()


def _request_email(pk: int, value: str):
    return lambda: (
        profile.update_profile(
            Account.objects.get(pk=pk), {"current": PASSWORD, "email": value}, source_address=None
        ).pk
    )


def _confirm(pk: int, code: str):
    return lambda: (
        profile.confirm_change(
            Account.objects.get(pk=pk), OtpPurpose.EMAIL_CHANGE, code, source_address=None
        ).email
    )


def _reapply(pk: int, email: str):
    def run():
        data = {
            "name": "Ravi Kumar",
            "email": email,
            "phone": "9123456780",
            "institution": "City Engineering College",
            "city": "Pune",
            "year": "3",
            "program": "B.E.",
            "password": PASSWORD,
            "id_document": SimpleUploadedFile("new.png", PNG, content_type="image/png"),
            "reapplying": Account.objects.get(pk=pk),
        }
        return approval.signup_external(data, source_address=None).pk

    return run


def _deleted_rows(pk: int, action: AuditAction) -> list[AuditLog]:
    return list(AuditLog.objects.filter(target_type="account", target_id=str(pk), action=action))


def _pending(pk: int) -> list[PendingProfileChange]:
    return list(PendingProfileChange.objects.filter(account_id=pk).order_by("pk"))


def _exists(name: str) -> bool:
    return storage.private_storage().exists(name)


# --- 1. SD-90 job against update_profile -------------------------------------------------------------------


def test_the_job_holding_the_account_makes_update_profile_wait_and_nothing_deadlocks(monkeypatch, observer):
    """Race 1, job first. Mutation caught: dropping the G1 account lock (plan 6.2): `update_profile` would
    then retire the row the job holds, and the job's audit insert would need the account `update_profile`
    holds (a deadlock, so `_run` raises)."""
    pk = _participant()
    due = _due_pending(pk, "old-value@example.com")
    new_value = f"new-{uuid.uuid4().hex[:8]}@example.com"

    results = pause_race(
        monkeypatch,
        observer,
        _pending_job(),
        _request_email(pk, new_value),
        owner=retention,
        name="after_pending_rows_locked",  # the job holds the account and the due row, uncommitted
    )

    assert results["first"] == ("ok", 1) and results["second"] == ("ok", pk)
    rows = _pending(pk)
    assert [(r.new_value, r.consumed_at is None) for r in rows] == [(new_value, True)]  # exactly one live
    assert due not in [r.pk for r in rows]  # the job deleted the due row before update_profile saw it
    (audit,) = _deleted_rows(pk, AuditAction.PENDING_CHANGES_DELETED)
    assert audit.metadata["pending_change_ids"] == [due]


def test_update_profile_holding_the_account_makes_the_job_skip_it(monkeypatch, observer):
    """Race 1, `update_profile` first. The job returns while it is paused, having skipped the account; the
    request then retires the due row itself. Mutation caught: a job that waits instead of `SKIP LOCKED`."""
    pk = _participant()
    due = _due_pending(pk, "old-value@example.com")
    new_value = f"new-{uuid.uuid4().hex[:8]}@example.com"

    results = pause_race(
        monkeypatch,
        observer,
        _request_email(pk, new_value),
        _pending_job(),
        owner=profile,
        name="_request_change",
        before=True,  # `first` holds the account row and has retired nothing yet
        second_blocks=False,
    )

    assert results["first"] == ("ok", pk) and results["second"] == ("ok", 0)
    rows = {r.pk: r for r in _pending(pk)}
    assert rows[due].consumed_at is not None  # retired by the request, not deleted by the job
    live = [r for r in rows.values() if r.consumed_at is None]
    assert [r.new_value for r in live] == [new_value]
    assert _deleted_rows(pk, AuditAction.PENDING_CHANGES_DELETED) == []


# --- 2. SD-90 job against confirm_change --------------------------------------------------------------------


def _live_pending_with_code(pk: int, value: str) -> tuple[int, str]:
    """A committed live email change 40 days old, and a live code minted after it; the row id and the code."""
    row = _due_pending(pk, value)
    code = committed(lambda: credentials.issue_otp(Account.objects.get(pk=pk), OtpPurpose.EMAIL_CHANGE)[0])
    return row, code


def test_confirmation_holding_the_account_makes_the_job_skip_and_the_change_applies(monkeypatch, observer):
    """Race 2, confirmation first. Mutation caught: a job that deletes a row a confirmation is applying."""
    pk = _participant()
    wanted = f"confirmed-{uuid.uuid4().hex[:8]}@example.com"
    row, code = _live_pending_with_code(pk, wanted)

    results = pause_race(
        monkeypatch,
        observer,
        _confirm(pk, code),
        _pending_job(),
        owner=profile,
        name="_retire_what_names_the_old_address",  # the new email is applied, uncommitted
        second_blocks=False,
    )

    assert results["first"] == ("ok", wanted) and results["second"] == ("ok", 0)
    assert Account.objects.get(pk=pk).email == wanted
    (kept,) = _pending(pk)
    assert kept.pk == row and kept.consumed_at is not None  # consumed, and not deleted
    assert _deleted_rows(pk, AuditAction.PENDING_CHANGES_DELETED) == []


def test_the_job_deleting_first_makes_the_confirmation_answer_otp_invalid_not_an_error(monkeypatch, observer):
    """Race 2, job first. Mutation caught: a confirmation that applies a deleted change, or a 500."""
    pk = _participant()
    wanted = f"confirmed-{uuid.uuid4().hex[:8]}@example.com"
    before = Account.objects.get(pk=pk).email
    row, code = _live_pending_with_code(pk, wanted)

    results = pause_race(
        monkeypatch,
        observer,
        _pending_job(),
        _confirm(pk, code),
        owner=retention,
        name="after_pending_rows_locked",
    )

    assert results["first"] == ("ok", 1)
    assert results["second"] == ("refused", 400, "OTP_INVALID")
    assert Account.objects.get(pk=pk).email == before
    assert _pending(pk) == []
    assert row not in [r.pk for r in _pending(pk)]


# --- 3. SD-92 job against a reapplication -------------------------------------------------------------------


def test_a_reapplication_holding_the_account_makes_the_job_skip_and_every_file_stays(monkeypatch, observer):
    """Race 3, reapplication first. Mutation caught: a job that deletes the documents of an account that is
    reopening verification."""
    pk, current, (earlier,) = _external(earlier=1)
    email = Account.objects.get(pk=pk).email

    results = pause_race(
        monkeypatch,
        observer,
        _reapply(pk, email),
        _documents_job(),
        owner=approval,
        name="_reapply",  # the state is PENDING_APPROVAL, uncommitted, the account locked
        second_blocks=False,
    )

    assert results["first"] == ("ok", pk) and results["second"] == ("ok", 0)
    person = Account.objects.get(pk=pk)
    assert person.state == AccountState.PENDING_APPROVAL and person.id_document_ref != current
    assert _exists(current) and _exists(earlier) and _exists(person.id_document_ref)
    assert committed(_documents_job()) == 0  # still held: the account is under review
    assert _exists(current) and _deleted_rows(pk, AuditAction.ID_DOCUMENTS_DELETED) == []


def test_the_job_deleting_first_lets_the_reapplication_commit_with_its_new_file(monkeypatch, observer):
    """Race 3, job first, paused after the deletions and before its commit. The reapplication waits for the
    account, then records `previous_document: ""` and keeps its new file. Mutation caught: a job that commits
    the cleared reference after the reapplication stored its own, or a reapplication that reads a stale
    reference."""
    pk, current, (earlier,) = _external(earlier=1)
    email = Account.objects.get(pk=pk).email

    results = pause_race(
        monkeypatch,
        observer,
        _documents_job(),
        _reapply(pk, email),
        owner=retention,
        name="after_files_deleted",
    )

    assert results["first"] == ("ok", 1) and results["second"] == ("ok", pk)
    person = Account.objects.get(pk=pk)
    assert person.state == AccountState.PENDING_APPROVAL
    assert storage.is_generated_name(person.id_document_ref) and _exists(person.id_document_ref)
    assert person.id_document_ref not in (current, earlier)
    assert not _exists(current) and not _exists(earlier)
    latest = AuditLog.objects.filter(
        target_type="account", target_id=str(pk), action=AuditAction.APPROVAL_REQUESTED
    ).latest("id")
    assert latest.metadata["previous_document"] == ""
    (deleted,) = _deleted_rows(pk, AuditAction.ID_DOCUMENTS_DELETED)
    assert deleted.metadata["documents"] == [current, earlier]


# --- 4. Either job against a connection holding the account -------------------------------------------------


def _holder():
    db = connection.settings_dict
    conn = connect_guarded(
        host=db["HOST"], port=db["PORT"], dbname=db["NAME"], user=db["USER"], password=db["PASSWORD"]
    )
    conn.execute("SET lock_timeout = '10s'")
    return conn


@pytest.mark.parametrize("mode", ["FOR UPDATE", "FOR NO KEY UPDATE"])
def test_the_documents_job_skips_an_account_another_connection_holds_and_the_next_run_does_it(mode):
    """Race 4 (the email worker takes `FOR NO KEY UPDATE`). Mutation caught: a job that waits for the lock."""
    pk, current, _ = _external()
    holder = _holder()
    try:
        holder.execute(f"SELECT id FROM accounts_account WHERE id = %s {mode}", [pk])  # noqa: S608
        assert committed(_documents_job()) == 0  # returned at once, account skipped
        assert Account.objects.get(pk=pk).id_document_ref == current and _exists(current)
        assert _deleted_rows(pk, AuditAction.ID_DOCUMENTS_DELETED) == []
    finally:
        holder.rollback()
        holder.close()
    assert committed(_documents_job()) == 1
    assert Account.objects.get(pk=pk).id_document_ref == "" and not _exists(current)


@pytest.mark.parametrize("mode", ["FOR UPDATE", "FOR NO KEY UPDATE"])
def test_the_pending_job_skips_an_account_another_connection_holds_and_the_next_run_does_it(mode):
    """Race 4 for SD-90. Mutation caught: a job that waits for the lock."""
    pk = _participant()
    row = _due_pending(pk, "old-value@example.com")
    holder = _holder()
    try:
        holder.execute(f"SELECT id FROM accounts_account WHERE id = %s {mode}", [pk])  # noqa: S608
        assert committed(_pending_job()) == 0
        assert [r.pk for r in _pending(pk)] == [row]
    finally:
        holder.rollback()
        holder.close()
    assert committed(_pending_job()) == 1
    assert _pending(pk) == []


# --- 5. Two concurrent runs ---------------------------------------------------------------------------------


def test_two_concurrent_pending_runs_delete_each_row_once_with_one_audit_row(monkeypatch, observer):
    """Race 5, SD-90. The second run starts while the first holds the account and its rows."""
    pk = _participant()
    ids = [_due_pending(pk, "one@example.com", consumed=True), _due_pending(pk, "two@example.com")]

    results = pause_race(
        monkeypatch,
        observer,
        _pending_job(),
        _pending_job(),
        owner=retention,
        name="after_pending_rows_locked",
        second_blocks=False,
    )

    assert results["first"] == ("ok", 2) and results["second"] == ("ok", 0)
    assert _pending(pk) == []
    (audit,) = _deleted_rows(pk, AuditAction.PENDING_CHANGES_DELETED)
    assert audit.metadata["pending_change_ids"] == sorted(ids)


def test_two_concurrent_document_runs_delete_each_file_once_with_one_audit_row(monkeypatch, observer):
    """Race 5, SD-92. The second run starts while the first holds the account, after its deletions."""
    pk, current, (earlier,) = _external(earlier=1)

    results = pause_race(
        monkeypatch,
        observer,
        _documents_job(),
        _documents_job(),
        owner=retention,
        name="after_files_deleted",
        second_blocks=False,
    )

    assert results["first"] == ("ok", 1) and results["second"] == ("ok", 0)
    assert Account.objects.get(pk=pk).id_document_ref == ""
    assert not _exists(current) and not _exists(earlier)
    (audit,) = _deleted_rows(pk, AuditAction.ID_DOCUMENTS_DELETED)
    assert audit.metadata["documents"] == [current, earlier] and audit.metadata["already_absent"] == []
