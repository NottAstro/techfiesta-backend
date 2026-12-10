"""SD-92 retention of ID documents (NFR-PRIV-3; plan 4.15a RT-6 to RT-10, RT-12; SD-109 (5)).

An external account that is `ACTIVE` or `REJECTED`, whose latest approve or reject decision (read from the
audit log) is 89 days old or more (90 less the one-day margin), loses every ID document and its reference
is cleared. `SUSPENDED` accounts are held; `PENDING_OTP`, `PENDING_APPROVAL` and NMIMS accounts are
never touched.
The two-connection races are in `backend/tests_committed/test_retention_races.py`.
"""

from __future__ import annotations

import json
import logging
import os

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts import retention, storage
from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit import serializers
from apps.audit.actions import REASON_REQUIRED, AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused
from tests.accounts.profile_api import signed_in
from tests.accounts.retention_helpers import (
    DAY,
    NOW,
    PNG,
    SECOND,
    audits,
    decided_account,
    decision_row,
    everything,
    file_exists,
    make_account,
    reapplication_row,
    stored_file,
)

pytestmark = pytest.mark.django_db
GONE = AuditAction.ID_DOCUMENTS_DELETED
EIGHTY_NINE = 89 * DAY
STATES = [
    pytest.param(AccountState.ACTIVE, id="approved"),
    pytest.param(AccountState.REJECTED, id="rejected"),
]


@pytest.fixture(autouse=True)
def private_root(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    return tmp_path / "private"


def _ref(person: Account) -> str:
    return Account.objects.get(pk=person.pk).id_document_ref


# --- the generated-name guard and the raising storage helper (finding 3, FR-SEC-1, FR-DATA-23) ------------


HEX = "0123456789abcdef" * 2


@pytest.mark.srs("FR-SEC-1", "FR-DATA-23", "NFR-PRIV-3", scope="infrastructure")
@pytest.mark.parametrize(
    "name",
    [
        f"id-documents/{HEX}.png",
        f"id-documents/{HEX}.jpg",
        f"id-documents/{HEX}.pdf",
        f"id-documents/{HEX}_aB3dE5g.png",
    ],
)
def test_names_this_system_generated_are_recognised(name):
    assert storage.is_generated_name(name) is True


@pytest.mark.srs("FR-SEC-1", "FR-DATA-23", "NFR-PRIV-3", scope="infrastructure")
@pytest.mark.parametrize(
    "name",
    [
        "",
        None,
        f"id-documents/{HEX}.png"
        + chr(10),  # a trailing newline: `$` would let it through, `fullmatch` does not
        f"id-documents/{HEX[:-1]}.png",
        f"id-documents/{HEX.upper()}.png",
        f"id-documents/{HEX}_short.png",
        f"id-documents/{HEX}.exe",
        f"id-documents/{HEX}.PNG",
        f"id-documents/sub/{HEX}.png",
        f"/id-documents/{HEX}.png",
        f"../id-documents/{HEX}.png",
        f"id-documents/../{HEX}.png",
        f"other/{HEX}.png",
        f"id-documents/{HEX}.png.exe",
    ],
)
def test_other_names_are_not_generated_names(name):
    """Mutation caught: `re.match` with `$`, an unanchored pattern, or a looser character class."""
    assert storage.is_generated_name(name) is False


@pytest.mark.srs("FR-SEC-1", "NFR-PRIV-3", scope="infrastructure")
def test_the_raising_helper_deletes_reports_a_missing_file_and_raises_everything_else(monkeypatch):
    """Mutation caught: the helper built on `delete_quietly`, which swallows every OSError, or on
    `FileSystemStorage.delete`, which cannot tell a missing file from a deleted one (finding 3)."""
    name = stored_file()
    assert storage.delete_generated_id_document(name) is True and not file_exists(name)
    assert storage.delete_generated_id_document(name) is False  # already missing: not an error
    again = stored_file()

    def refuse(path, *args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(storage.os, "remove", refuse)
    with pytest.raises(PermissionError):
        storage.delete_generated_id_document(again)
    storage.delete_quietly(again)  # the quiet helper would have hidden exactly this error
    assert file_exists(again)
    with pytest.raises(ValueError):
        storage.delete_generated_id_document("../outside.png")


@pytest.mark.srs("FR-SEC-1", "FR-DATA-23", "NFR-PRIV-3", scope="infrastructure")
def test_delete_id_documents_refuses_the_whole_call_before_touching_any_file():
    """Mutation caught: deleting the valid names first and only then noticing a bad one."""
    person = make_account(AccountState.ACTIVE)
    good = stored_file()
    with pytest.raises(ValueError):
        retention.delete_id_documents(person, [good, "../outside.png"])
    assert file_exists(good)
    assert retention.delete_id_documents(person, [good]) == []
    assert not file_exists(good)


# --- eligibility (RT-6, SD-109 (5)) -----------------------------------------------------------------------


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
@pytest.mark.parametrize("state", STATES)
def test_a_decided_account_keeps_its_document_one_second_short_of_89_days_and_loses_it_at_89(state):
    """Mutation caught: a 90-day cutoff, a strict `<`, counting from account creation, or selecting only
    approved accounts."""
    near = decided_account(state, age=EIGHTY_NINE - SECOND)
    due = decided_account(state, age=EIGHTY_NINE)
    near_ref, due_ref = _ref(near), _ref(due)

    assert retention.delete_due_id_documents(now=NOW) == 1

    assert _ref(near) == near_ref and file_exists(near_ref)
    assert _ref(due) == "" and not file_exists(due_ref)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_current_and_every_earlier_document_are_deleted_together_and_listed_once():
    """Mutation caught: deleting only the current reference (SD-92 (c)), not de-duplicating, or reading
    `previous_document` from the wrong rows."""
    earlier, current = stored_file(), stored_file()
    person = make_account(AccountState.ACTIVE, ref=current)
    reapplication_row(person, earlier)
    reapplication_row(person, earlier)  # the same name twice
    reapplication_row(person, "")  # a reapplication that recorded no earlier document
    decision_row(person, NOW - EIGHTY_NINE)

    assert retention.delete_due_id_documents(now=NOW) == 1

    assert _ref(person) == "" and not file_exists(current) and not file_exists(earlier)
    (row,) = audits(person, GONE)
    assert row.metadata["documents"] == [current, earlier]


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_suspended_account_is_held_however_old_its_decision():
    """Owner decision SD-109 (5). Mutation caught: adding SUSPENDED to the selected states."""
    person = decided_account(AccountState.SUSPENDED, age=400 * DAY)
    ref = _ref(person)

    assert retention.delete_due_id_documents(now=NOW) == 0

    assert _ref(person) == ref and file_exists(ref) and audits(person, GONE) == []


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_reinstated_account_counts_from_its_latest_decision_and_loses_its_documents_at_the_next_run():
    """SD-109: the clock is not restarted by a suspension or a reinstatement."""
    person = decided_account(AccountState.SUSPENDED, age=120 * DAY)
    ref = _ref(person)
    assert retention.delete_due_id_documents(now=NOW) == 0 and file_exists(ref)
    Account.objects.filter(pk=person.pk).update(state=AccountState.ACTIVE)  # reinstated (test setup)

    assert retention.delete_due_id_documents(now=NOW) == 1

    assert _ref(person) == "" and not file_exists(ref)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
@pytest.mark.parametrize("state", [AccountState.PENDING_APPROVAL, AccountState.PENDING_OTP])
def test_an_account_still_in_verification_keeps_every_file_even_with_an_old_decision_row(state):
    """A reapplication reopens verification (SD-92 (b)). The old rejection is in the audit log, so only the
    state protects the files. Mutation caught: selecting without a state filter, or only by the decision
    row."""
    earlier, current = stored_file(), stored_file()
    person = make_account(state, ref=current)
    decision_row(person, NOW - 200 * DAY, AuditAction.REJECTED)
    reapplication_row(person, earlier)

    assert retention.delete_due_id_documents(now=NOW) == 0

    assert _ref(person) == current and file_exists(current) and file_exists(earlier)
    assert audits(person, GONE) == []


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_clock_restarts_at_the_next_decision_not_the_first():
    """The first decision is exactly 89 days old, the second 10. Mutation caught: taking the earliest
    decision (`min` for `max`), in the candidate query or in the re-check under the lock."""
    person = decided_account(AccountState.ACTIVE, age=EIGHTY_NINE)
    decision_row(person, NOW - 10 * DAY, AuditAction.APPROVED)
    ref = _ref(person)

    assert retention.delete_due_id_documents(now=NOW) == 0
    assert _ref(person) == ref and file_exists(ref)

    assert retention.delete_due_id_documents(now=NOW + 79 * DAY) == 1  # 89 days after the second decision
    assert _ref(person) == "" and not file_exists(ref)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_an_nmims_account_with_a_reference_and_a_real_file_is_never_touched():
    """Mutation caught: selecting by state alone, without `participant_type == EXTERNAL`."""
    name = stored_file()
    student = make_account(AccountState.ACTIVE, participant_type=ParticipantType.NMIMS, ref=name)
    decision_row(student, NOW - 400 * DAY)

    assert retention.delete_due_id_documents(now=NOW) == 0

    assert _ref(student) == name and file_exists(name) and audits(student, GONE) == []


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_no_decision_row_means_the_account_is_kept():
    """Fail safe (RT-6). Mutation caught: treating a missing decision as infinitely old."""
    name = stored_file()
    person = make_account(AccountState.ACTIVE, ref=name)

    assert retention.delete_due_id_documents(now=NOW) == 0

    assert _ref(person) == name and file_exists(name)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("../outside.png", id="traversal"),
        pytest.param("id-documents/../../outside.png", id="nested-traversal"),
        pytest.param("id-documents/short.png", id="not-generated"),
        pytest.param(f"id-documents/{HEX}.png" + chr(10), id="trailing-newline"),
    ],
)
@pytest.mark.parametrize("where", ["current", "earlier"])
def test_a_stored_name_that_is_not_generated_skips_the_account_and_touches_no_file(private_root, bad, where):
    """RT-7. The account also holds a valid file; it must survive. Mutation caught: deleting the valid names
    and ignoring the bad one, or deleting by the stored name without the pattern guard."""
    outside = private_root.parent / "outside.png"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes(PNG)
    good = stored_file()
    if where == "current":
        person = make_account(AccountState.ACTIVE, ref=bad)
        reapplication_row(person, good)
    else:
        person = make_account(AccountState.ACTIVE, ref=good)
        reapplication_row(person, bad)
    decision_row(person, NOW - 200 * DAY)

    assert retention.delete_due_id_documents(now=NOW) == 0

    assert outside.exists() and file_exists(good) and _ref(person) == (bad if where == "current" else good)
    assert audits(person, GONE) == []


# --- what a run writes (RT-8, RT-10) -----------------------------------------------------------------------


@pytest.mark.srs("NFR-PRIV-3", "FR-AUD-1", scope="infrastructure")
def test_the_audit_row_names_the_documents_and_the_decision_time_and_nothing_personal():
    """Mutation caught: a wrong actor, a reason, a missing or personal value, or a missing already-absent
    list."""
    present = stored_file()
    missing = "id-documents/" + "a" * 32 + ".png"  # a reference whose file is already gone
    person = make_account(AccountState.ACTIVE, ref=present)
    reapplication_row(person, missing)
    decision_row(person, NOW - EIGHTY_NINE)

    assert retention.delete_due_id_documents(now=NOW) == 1

    (row,) = audits(person, GONE)
    assert (row.actor_id, row.actor_role, row.participant_id) == (None, "SYSTEM", person.pk)
    assert (row.target_type, row.target_id, row.reason) == ("account", str(person.pk), "")
    assert row.metadata == {
        "documents": [present, missing],
        "already_absent": [missing],
        "verification_closed_at": (NOW - EIGHTY_NINE).isoformat(),
        "rule": "SD-92",
        "max_age_days": 90,
    }
    text = everything(row)
    assert person.email not in text and "Retention Test" not in text
    assert GONE not in REASON_REQUIRED


@pytest.mark.srs("NFR-PRIV-3", "FR-AUD-3", scope="infrastructure")
def test_a_participants_own_history_never_shows_the_record_or_its_names():
    """P-1 a: a participant's own history lists the rows they acted in, and a SYSTEM row is not one of them
    (plan §7 said otherwise; corrected in the slice record). `own_row` would hide the metadata anyway (P-3).
    Mutation caught: a retention row that leaks the stored names to the participant."""
    name = stored_file()
    person = decided_account(AccountState.ACTIVE, age=EIGHTY_NINE, ref=name)
    assert retention.delete_due_id_documents(now=NOW) == 1
    (row,) = audits(person, GONE)

    shown = serializers.own_row(row)
    assert "metadata" not in shown and name not in json.dumps(shown)
    over_http = signed_in(person).get("/api/audit/mine?page_size=50")
    assert over_http.status_code == 200
    assert not [r for r in over_http.json()["results"] if r["action"] == GONE]
    assert name not in over_http.content.decode()
    assert name in json.dumps(serializers.admin_row(row))  # the Admin view keeps it


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_second_run_does_nothing_and_an_empty_reference_is_never_selected():
    """Mutation caught: selecting accounts whose reference is already empty, or a second audit row."""
    person = decided_account(AccountState.ACTIVE, age=EIGHTY_NINE)
    empty = make_account(AccountState.ACTIVE, ref="")
    decision_row(empty, NOW - 300 * DAY)
    assert retention.delete_due_id_documents(now=NOW) == 1
    rows = AuditLog.objects.filter(action=GONE).count()

    assert retention.delete_due_id_documents(now=NOW) == 0

    assert AuditLog.objects.filter(action=GONE).count() == rows == 1
    assert audits(empty, GONE) == [] and _ref(person) == ""


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_run_handles_at_most_the_limit_in_ascending_id_order():
    first = decided_account(age=EIGHTY_NINE)
    second = decided_account(age=EIGHTY_NINE)
    third = decided_account(age=EIGHTY_NINE)

    assert retention.delete_due_id_documents(now=NOW, limit=2) == 2

    assert (_ref(first), _ref(second)) == ("", "") and _ref(third) != ""
    assert retention.delete_due_id_documents(now=NOW, limit=2) == 1


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_database_work_and_every_deferred_check_come_before_the_first_file_deletion(monkeypatch):
    """Finding 9 / RT-8. Mutation caught: deleting a file before the audit insert, or removing
    `SET CONSTRAINTS ALL IMMEDIATE` (a failing deferred check would then surface only at commit, after the
    irreversible step), or locking the account in a mode other than `FOR NO KEY UPDATE SKIP LOCKED`."""
    decided_account(AccountState.ACTIVE, age=EIGHTY_NINE)
    marks: list[int] = []
    real = storage.delete_generated_id_document

    with CaptureQueriesContext(connection) as ctx:

        def spy(name):
            marks.append(len(ctx.captured_queries))
            return real(name)

        monkeypatch.setattr(storage, "delete_generated_id_document", spy)
        assert retention.delete_due_id_documents(now=NOW) == 1
    sql = [q["sql"] for q in ctx.captured_queries]  # read at once: a later request replaces the log

    def first(fragment: str) -> int:
        return next(i for i, text in enumerate(sql) if fragment in text)

    update = first('UPDATE "accounts_account" SET "id_document_ref"')
    insert = first('INSERT INTO "audit_auditlog"')
    constraints = first("SET CONSTRAINTS ALL IMMEDIATE")
    assert marks and update < insert < constraints < min(marks)
    lock_sql = next(t for t in sql if "SKIP LOCKED" in t and 'FROM "accounts_account"' in t)
    assert "FOR NO KEY UPDATE SKIP LOCKED" in lock_sql and sql.index(lock_sql) < update


# --- failures (RT-8, finding 2, plan 4.3) ----------------------------------------------------------------


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_storage_error_on_one_account_rolls_it_back_and_the_others_are_still_processed(monkeypatch, caplog):
    """Finding 2. Mutation caught: an error that aborts the run, one that commits the cleared reference
    while a file remains, or a log that quotes the error text or a path."""
    gone_first, still_there = stored_file(), stored_file()
    bad = make_account(AccountState.ACTIVE, ref=gone_first)
    reapplication_row(bad, still_there)
    decision_row(bad, NOW - EIGHTY_NINE)
    good = decided_account(AccountState.ACTIVE, age=EIGHTY_NINE)
    good_ref = _ref(good)
    real_remove = os.remove

    def flaky_remove(path, *args, **kwargs):
        if str(path).endswith(still_there.split("/")[-1]):
            raise PermissionError("denied: /private/path/" + still_there)
        return real_remove(path, *args, **kwargs)

    monkeypatch.setattr(storage.os, "remove", flaky_remove)
    with caplog.at_level(logging.INFO, logger="apps.accounts.retention"):
        assert retention.delete_due_id_documents(now=NOW) == 1

    assert _ref(bad) == gone_first and audits(bad, GONE) == []  # rolled back whole: the reference is kept
    assert file_exists(still_there) and not file_exists(gone_first)  # the first file is already gone
    assert _ref(good) == "" and not file_exists(good_ref)
    assert f"account {bad.pk}" in caplog.text
    assert (
        "denied" not in caplog.text and still_there not in caplog.text and "/private/path" not in caplog.text
    )

    monkeypatch.setattr(storage.os, "remove", real_remove)  # the next run finishes the account
    assert retention.delete_due_id_documents(now=NOW) == 1
    (row,) = audits(bad, GONE)
    assert _ref(bad) == "" and row.metadata["already_absent"] == [gone_first]
    assert not file_exists(still_there)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_crash_after_the_deletions_leaves_the_database_unchanged_and_the_download_is_404(monkeypatch):
    """Plan 4.3 (crash window). The AUD-17 branch answers 404 for the reference whose file is gone; the next
    run completes with `already_absent`. Mutation caught: a commit before the files go, or a 500."""
    person = decided_account(AccountState.ACTIVE, age=EIGHTY_NINE)
    name = _ref(person)
    admin = signed_in(account(role=Role.ADMIN))
    assert admin.get(f"/api/admin/accounts/{person.pk}/id-document").status_code == 200

    def crash():
        raise RuntimeError("crash after the deletions")

    real_hook = retention.after_files_deleted
    monkeypatch.setattr(retention, "after_files_deleted", crash)
    assert retention.delete_due_id_documents(now=NOW) == 0  # isolated: counted as an error, not raised

    assert _ref(person) == name and audits(person, GONE) == [] and not file_exists(name)
    body = refused(admin.get(f"/api/admin/accounts/{person.pk}/id-document"), 404, "NOT_FOUND")
    assert body["message"] == "There is no ID document for this account."

    monkeypatch.setattr(retention, "after_files_deleted", real_hook)
    assert retention.delete_due_id_documents(now=NOW) == 1
    (row,) = audits(person, GONE)
    assert _ref(person) == "" and row.metadata["already_absent"] == [name]


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_after_a_completed_run_the_download_is_404_with_the_standard_body():
    person = decided_account(AccountState.ACTIVE, age=EIGHTY_NINE)
    admin = signed_in(account(role=Role.ADMIN))
    assert retention.delete_due_id_documents(now=NOW) == 1

    body = refused(admin.get(f"/api/admin/accounts/{person.pk}/id-document"), 404, "NOT_FOUND")
    assert body["message"] == "There is no ID document for this account."


# --- Regression: a reapplication after deletion needs a new document (RT-12; FR-TEAM-10, FR-TEAM-13) -------


def _reapply_form(email: str, document: bytes | None) -> dict:
    form = {
        "name": "Ravi Kumar",
        "email": email,
        "phone": "9123456780",
        "institution": "City Engineering College",
        "city": "Pune",
        "year": "3",
        "program": "B.E.",
        "password": PASSWORD,
        "consent": "true",
    }
    if document is not None:
        form["id_document"] = SimpleUploadedFile("card.png", document, content_type="image/png")
    return form


@pytest.mark.srs("FR-TEAM-10", "FR-TEAM-13", "NFR-PRIV-3", scope="infrastructure")
def test_a_rejected_applicant_whose_document_was_deleted_must_upload_a_new_one_to_reapply():
    """Mutation caught: a reapplication that is accepted without a new upload, or that records the deleted
    (now empty) reference as an earlier document."""
    person = decided_account(AccountState.REJECTED, age=EIGHTY_NINE)
    assert retention.delete_due_id_documents(now=NOW) == 1
    api = Api()

    without = api.client.post(
        "/api/auth/signup/external", _reapply_form(person.email, None), HTTP_X_CSRFTOKEN=api.token
    )
    refused(without, 400, "VALIDATION_FAILED")
    assert Account.objects.get(pk=person.pk).state == AccountState.REJECTED

    with_one = api.client.post(
        "/api/auth/signup/external", _reapply_form(person.email, PNG), HTTP_X_CSRFTOKEN=api.token
    )
    assert with_one.status_code == 201 and with_one.json()["account"]["state"] == "PENDING_APPROVAL"
    reapplied = Account.objects.get(pk=person.pk)
    assert reapplied.state == AccountState.PENDING_APPROVAL and storage.is_generated_name(
        reapplied.id_document_ref
    )
    assert file_exists(reapplied.id_document_ref)
    latest = AuditLog.objects.filter(
        target_type="account", target_id=str(person.pk), action=AuditAction.APPROVAL_REQUESTED
    ).latest("id")
    assert latest.metadata["previous_document"] == ""
    admin = signed_in(account(role=Role.ADMIN))
    download = admin.get(f"/api/admin/accounts/{person.pk}/id-document")
    assert download.status_code == 200 and b"".join(download.streaming_content) == PNG


# --- Review of the implementation (Agent H): fail closed, and the re-check under the lock ------------------


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_missing_id_document_directory_fails_the_run_and_changes_nothing(settings, tmp_path):
    """4.15a review H-1. A worker that cannot see the private media (another path, a missing volume) must
    not read every file as "already absent". Mutation caught: drop the root check (every reference would be
    cleared and committed while the real files remain)."""
    name = stored_file()
    person = decided_account(AccountState.ACTIVE, age=EIGHTY_NINE, ref=name)
    real_file = storage.private_storage().path(name)
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "not-mounted")
    with pytest.raises(storage.IdDocumentStorageMissing):
        retention.delete_due_id_documents(now=NOW)
    assert Account.objects.get(pk=person.pk).id_document_ref == name
    assert not audits(person, GONE)
    assert os.path.exists(real_file)
    with pytest.raises(storage.IdDocumentStorageMissing):  # the helpers fail closed on their own as well
        storage.delete_generated_id_document(name)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
@pytest.mark.parametrize("change", ["reapplied", "suspended", "decided again"])
def test_a_change_committed_after_the_candidate_read_is_caught_by_the_recheck_under_the_lock(
    monkeypatch, change
):
    """4.15a review H-2. The candidate list is read once per run; a reapplication, a suspension or a new
    decision can commit before the account is locked. Mutation caught: remove the re-check under the lock
    (the new upload of a reapplying account, or a suspended account's documents, would be deleted)."""
    name = stored_file()
    person = decided_account(AccountState.ACTIVE, age=EIGHTY_NINE, ref=name)
    real_lock = retention._lock_account

    def lock_after_a_concurrent_commit(account_id):
        if change == "reapplied":
            Account.objects.filter(pk=account_id).update(state=AccountState.PENDING_APPROVAL)
        elif change == "suspended":
            Account.objects.filter(pk=account_id).update(state=AccountState.SUSPENDED)
        else:
            decision_row(person, NOW)
        return real_lock(account_id)

    monkeypatch.setattr(retention, "_lock_account", lock_after_a_concurrent_commit)
    assert retention.delete_due_id_documents(now=NOW) == 0
    assert Account.objects.get(pk=person.pk).id_document_ref == name
    assert file_exists(name)
    assert not audits(person, GONE)
