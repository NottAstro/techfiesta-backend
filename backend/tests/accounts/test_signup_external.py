"""External signup, ID upload, the Admin approval queue and the decision (Phase 2 Task 8).

FR-TEAM-8–14, FR-SEC-1, FR-DATA-23, NFR-PRIV-1; OD-12 (reapplication); I-1, I-12; AT-ACC-09–12, 18–20;
AT-SEC-06 (ID documents only), AT-SEC-07. Requests go through the real endpoints with CSRF and cookies.
"""

from __future__ import annotations

import re
import threading
import time

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, connections

from apps.accounts import storage
from apps.accounts.models import Account, AccountState, EmailOtp, ParticipantType, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.festival.models import PlatformSettings
from tests.accounts.auth_api import PASSWORD, Api, account, last_code, refused
from tests.db_guard import connect_guarded

pytestmark = pytest.mark.django_db
SIGNUP_URL, QUEUE_URL = "/api/auth/signup/external", "/api/admin/accounts/external"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"\x00" * 64


@pytest.fixture(autouse=True)
def private_root(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    return tmp_path / "private"


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _form(
    email: str = "ravi@college.test", document: bytes | None = PNG, name: str = "card.png", **extra
) -> dict:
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
        **extra,
    }
    if document is not None:
        form["id_document"] = SimpleUploadedFile(name, document, content_type="image/png")
    return form


def _submit(api: Api, form: dict):
    return api.client.post(SIGNUP_URL, form, HTTP_X_CSRFTOKEN=api.token)


def _admin_api() -> Api:
    api = Api()
    assert api.login(account(role=Role.ADMIN).email).status_code == 200
    return api


def _verified_applicant(sent, email: str = "ravi@college.test") -> Account:
    api = Api()
    assert sent(lambda: _submit(api, _form(email))).status_code == 201
    assert api.post("/api/auth/otp/verify", {"email": email, "otp": last_code()}).status_code == 200
    return Account.objects.get(email=email)


def _decide(admin: Api, applicant: Account, decision: str, reason: str = "Checked the ID card", sent=None):
    url = f"/api/admin/accounts/external/{applicant.pk}/decision"
    call = lambda: admin.post(url, {"decision": decision, "reason": reason})  # noqa: E731
    return sent(call) if sent else call()


def _stored_files(root) -> list:
    return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


# --- Signup and verification (FR-TEAM-8, 8a, 8b; I-1) -------------------------------------------------------


@pytest.mark.srs("FR-TEAM-8", "FR-TEAM-8a", "FR-TEAM-8b", "AT-ACC-18")
def test_AT_ACC_18_an_external_signup_is_pending_otp_gets_an_otp_and_is_not_yet_queued(sent):
    api = Api()
    response = sent(lambda: _submit(api, _form()))
    assert response.status_code == 201, response.content
    assert response.json() == {"ok": True, "account": {"state": "PENDING_OTP", "email": "ravi@college.test"}}
    applicant = Account.objects.get()
    assert (applicant.participant_type, applicant.state) == (
        ParticipantType.EXTERNAL,
        AccountState.PENDING_OTP,
    )
    assert (applicant.institution_name, applicant.city, applicant.year_of_study) == (
        "City Engineering College",
        "Pune",
        "3",
    )
    assert applicant.sap_id is None and applicant.consent_at is not None
    assert mail.outbox[0].to == ["ravi@college.test"] and re.search(r"code is: \d{6}", mail.outbox[0].body)
    assert _admin_api().get(QUEUE_URL).json()["count"] == 0


@pytest.mark.srs("FR-TEAM-8a", "FR-TEAM-8b", "FR-TEAM-11", "AT-ACC-19")
def test_AT_ACC_19_a_verified_external_account_is_pending_approval_and_in_the_queue(sent):
    applicant = _verified_applicant(sent)
    assert applicant.state == AccountState.PENDING_APPROVAL and applicant.unique_user_id is None
    body = _admin_api().get(QUEUE_URL).json()
    assert body["ok"] is True and body["count"] == 1
    entry = body["results"][0]
    assert entry == {
        "id": applicant.pk,
        "name": "Ravi Kumar",
        "email": "ravi@college.test",
        "phone": "9123456780",
        "institution": "City Engineering College",
        "city": "Pune",
        "year": "3",
        "program": "B.E.",
        "state": "PENDING_APPROVAL",
        "submitted_at": applicant.created_at.isoformat(),
        "id_document": f"/api/admin/accounts/{applicant.pk}/id-document",
    }
    assert AuditLog.objects.filter(participant=applicant, action=AuditAction.APPROVAL_REQUESTED).count() == 1


@pytest.mark.srs("FR-TEAM-8", "FR-TEAM-11", "AT-ACC-10", scope="infrastructure")
def test_an_external_signup_reaches_pending_approval_and_the_queue_only_through_verification(sent):
    # AT-ACC-10's "created PENDING_APPROVAL" is read through I-1 (C-03): FR-TEAM-8a puts the OTP step first.
    # "Cannot register" waits for the registration endpoints (Phase 4); the gate already refuses this state.
    applicant = _verified_applicant(sent)
    api = Api()
    api.login(applicant.email)
    refused(api.get("/api/admin/config"), 403, "APPROVAL_PENDING")


@pytest.mark.srs("FR-TEAM-10", "AT-ACC-09")
def test_AT_ACC_09_an_external_signup_without_an_id_document_is_refused(private_root):
    body = refused(_submit(Api(), _form(document=None)), 400, "VALIDATION_FAILED")
    assert "id_document" in body["errors"] and body["field"] is not None
    assert not Account.objects.exists() and _stored_files(private_root) == []


@pytest.mark.srs("FR-TEAM-9")
@pytest.mark.parametrize(
    ("override", "field"),
    [({"institution": ""}, "institution"), ({"city": ""}, "city"), ({"year": "9"}, "year"),
     ({"consent": "false"}, "consent"), ({"phone": "12345"}, "phone"), ({"password": "short"}, "password")],
)  # fmt: skip
def test_every_external_form_rule_is_enforced_by_the_server(override, field, private_root):
    body = refused(_submit(Api(), _form(**override)), 400, "VALIDATION_FAILED")
    assert field in body["errors"]
    assert not Account.objects.exists() and _stored_files(private_root) == []


@pytest.mark.srs("FR-TEAM-9")
@pytest.mark.parametrize(
    "field", ["name", "email", "phone", "institution", "city", "year", "password"]
)  # FR-TEAM-9's "Required: yes" rows other than the ID card (AT-ACC-09)
def test_FR_TEAM_9_every_required_field_is_enforced_when_absent_or_blank(field, private_root):
    missing = _form()
    del missing[field]  # a missing key, then a blank value
    blank = _form()
    blank[field] = ""  # (set on the dict: `name` is also the document's file-name parameter of _form)
    for form in (missing, blank):
        body = refused(_submit(Api(), form), 400, "VALIDATION_FAILED")
        assert field in body["errors"]
    assert not Account.objects.exists() and _stored_files(private_root) == []


@pytest.mark.srs("FR-TEAM-9")
def test_FR_TEAM_9_programme_is_optional_and_gender_is_not_required_at_signup(sent):
    # Programme: "Required: no". Gender: "conditional, required only for accommodation" (FR-TEAM-9,
    # FR-ACM-8: "where gender was not captured at signup"), so the form is complete without it (OD-15
    # builds the capture).
    for n, blank in enumerate((True, False)):
        form = _form(f"optional{n}@college.test", program="")
        if not blank:
            del form["program"]  # the key absent altogether
        assert "gender" not in form
        response = sent(lambda form=form: _submit(Api(), form))
        assert response.status_code == 201, response.content
        assert Account.objects.get(email=f"optional{n}@college.test").state == AccountState.PENDING_OTP


def test_an_email_already_registered_is_refused_on_the_email_field(sent):
    taken = account()
    body = refused(_submit(Api(), _form(email=taken.email.upper())), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"email": "An account with this email already exists."}


def test_a_failed_signup_transaction_leaves_no_stored_file(private_root, monkeypatch):
    from apps.accounts.services import approval

    def broken(*args, **kwargs):
        raise RuntimeError("audit store down")

    monkeypatch.setattr(approval.audit, "record", broken)
    refused(_submit(Api(), _form()), 500, "SERVER_ERROR")
    assert not Account.objects.exists() and _stored_files(private_root) == []


# --- Uploads (FR-SEC-1, FR-DATA-23; AT-SEC-06 for ID documents, AT-SEC-07) ----------------------------------


@pytest.mark.srs("FR-SEC-1", "AT-SEC-06", scope="infrastructure")
@pytest.mark.parametrize(
    ("content", "name"),
    [
        (b"MZ\x90\x00" + b"\x00" * 60, "card.exe"),
        (b"MZ\x90\x00" + b"\x00" * 60, "card.jpg"),  # an executable named like an image
        (b"\x7fELF\x02\x01\x01" + b"\x00" * 60, "card.png"),
        (b"#!/bin/sh\nrm -rf /\n", "card.pdf"),
        (b"<html><script>alert(1)</script></html>", "card.html"),
        (b"GIF89a" + b"\x00" * 60, "card.gif"),
    ],
)
def test_a_file_that_is_not_a_jpeg_png_or_pdf_is_refused_whatever_its_name(content, name, private_root):
    body = refused(_submit(Api(), _form(document=content, name=name)), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"id_document": "Upload a JPEG, PNG or PDF file."}
    assert not Account.objects.exists() and _stored_files(private_root) == []


@pytest.mark.parametrize(("content", "extension"), [(PNG, "png"), (JPEG, "jpg"), (PDF, "pdf")])
def test_the_type_comes_from_the_bytes_not_the_name_or_content_type(content, extension, sent, private_root):
    sent(lambda: _submit(Api(), _form(document=content, name="evil.exe")))
    assert Account.objects.get().id_document_ref.endswith(f".{extension}")


@pytest.mark.srs("FR-SEC-1", scope="infrastructure")
def test_an_oversized_or_empty_document_is_refused_and_the_limit_is_configurable(private_root):
    PlatformSettings.objects.filter(pk=1).update(id_document_max_bytes=1024)
    refused(_submit(Api(), _form(document=PNG + b"\x00" * 1024)), 400, "VALIDATION_FAILED")
    refused(_submit(Api(), _form(document=b"")), 400, "VALIDATION_FAILED")
    assert not Account.objects.exists() and _stored_files(private_root) == []


@pytest.mark.srs("AT-SEC-07")
@pytest.mark.srs("FR-SEC-1", "FR-DATA-23", scope="infrastructure")  # ID documents only; results later
def test_AT_SEC_07_the_stored_filename_is_system_generated(sent, private_root):
    sent(lambda: _submit(Api(), _form(name="Ravi Kumar ID card.png")))
    reference = Account.objects.get().id_document_ref
    assert re.fullmatch(r"id-documents/[0-9a-f]{32}\.png", reference)
    files = _stored_files(private_root)
    assert [f.name for f in files] == [reference.split("/")[1]] and "Ravi" not in reference
    with pytest.raises(NotImplementedError):
        storage.private_storage().url(reference)  # never servable by URL (FR-SEC-1)


# --- The ID document download (FR-TEAM-11, NFR-PRIV-1) ------------------------------------------------------


@pytest.mark.srs("FR-TEAM-11", "NFR-PRIV-1", "FR-SEC-1", scope="infrastructure")
def test_an_admin_downloads_the_id_document_as_a_non_executable_attachment(sent):
    applicant = _verified_applicant(sent)
    response = _admin_api().get(f"/api/admin/accounts/{applicant.pk}/id-document")
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == PNG
    assert response["Content-Type"] == "image/png" and response["X-Content-Type-Options"] == "nosniff"
    assert response["Content-Disposition"] == f'attachment; filename="id-document-{applicant.pk}.png"'
    assert response["Cache-Control"] == "no-store" and "sandbox" in response["Content-Security-Policy"]


# Audit finding 8 (2026-12-11): a download of an applicant's ID document is audited, by ids only.


@pytest.mark.srs("NFR-PRIV-1", "FR-AUD-1", scope="infrastructure")
def test_an_id_document_download_is_audited_with_ids_only_in_the_same_request(sent):
    applicant = _verified_applicant(sent)
    admin = account(role=Role.ADMIN)
    api = Api()
    api.login(admin.email)
    before = AuditLog.objects.filter(action=AuditAction.ID_DOCUMENT_VIEWED).count()
    assert api.get(f"/api/admin/accounts/{applicant.pk}/id-document").status_code == 200
    (entry,) = AuditLog.objects.filter(action=AuditAction.ID_DOCUMENT_VIEWED)[before:]
    assert (entry.actor_id, entry.actor_role) == (admin.pk, Role.ADMIN)
    assert (entry.participant_id, entry.target_type, entry.target_id) == (
        applicant.pk,
        "account",
        str(applicant.pk),
    )
    assert entry.created_at is not None and entry.reason == "" and entry.metadata == {}
    applicant.refresh_from_db()
    name = applicant.id_document_ref.rsplit("/", 1)[-1]
    assert name not in str(entry.__dict__)  # never the stored file name


@pytest.mark.srs("NFR-PRIV-1", scope="infrastructure")
def test_a_refused_or_failed_id_document_request_records_no_view(sent, monkeypatch):
    applicant = _verified_applicant(sent)
    other = account()  # an external participant with no document
    api = _admin_api()
    refused(api.get(f"/api/admin/accounts/{other.pk}/id-document"), 404, "NOT_FOUND")
    outsider = Api()
    outsider.login(account(role=Role.EVENT_COORDINATOR).email)
    refused(outsider.get(f"/api/admin/accounts/{applicant.pk}/id-document"), 403, "FORBIDDEN")

    def broken(*args, **kwargs):
        raise RuntimeError("audit store down")

    monkeypatch.setattr("apps.accounts.services.approval.audit.record", broken)
    refused(api.get(f"/api/admin/accounts/{applicant.pk}/id-document"), 500, "SERVER_ERROR")
    assert not AuditLog.objects.filter(
        action=AuditAction.ID_DOCUMENT_VIEWED
    ).exists()  # and no file was served


@pytest.mark.srs("NFR-PRIV-1", scope="infrastructure")
@pytest.mark.parametrize(
    "role", [Role.PARTICIPANT, Role.VOLUNTEER, Role.COIN_MANAGER, Role.EVENT_COORDINATOR]
)
def test_no_role_but_admin_reaches_the_queue_the_document_or_the_decision(role, sent):
    applicant = _verified_applicant(sent)
    api = Api()
    api.login(account(role=role).email)
    refused(api.get(QUEUE_URL), 403, "FORBIDDEN")
    refused(api.get(f"/api/admin/accounts/{applicant.pk}/id-document"), 403, "FORBIDDEN")
    refused(_decide(api, applicant, "APPROVE"), 403, "FORBIDDEN")
    refused(Api().get(QUEUE_URL), 401, "AUTHENTICATION_REQUIRED")
    assert Account.objects.get(pk=applicant.pk).state == AccountState.PENDING_APPROVAL


def test_a_missing_document_or_account_is_not_found():
    admin = _admin_api()
    refused(admin.get(f"/api/admin/accounts/{account().pk}/id-document"), 404, "NOT_FOUND")
    refused(admin.get("/api/admin/accounts/999999/id-document"), 404, "NOT_FOUND")


# --- The decision (FR-TEAM-11–14; I-12) ---------------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-12", "FR-TEAM-14", "FR-TEAM-17", "AT-ACC-11")
def test_AT_ACC_11_approval_activates_issues_the_unique_user_id_and_emails_without_any_otp(sent):
    applicant = _verified_applicant(sent)
    otps_before = EmailOtp.objects.count()
    response = _decide(_admin_api(), applicant, "APPROVE", sent=sent)
    assert response.status_code == 200, response.content
    applicant.refresh_from_db()
    assert applicant.state == AccountState.ACTIVE and re.fullmatch(
        r"TF26-[0-9A-Z]{8}", applicant.unique_user_id
    )
    assert response.json()["account"] == {
        "id": applicant.pk,
        "state": "ACTIVE",
        "unique_user_id": applicant.unique_user_id,
    }
    assert mail.outbox[-1].to == [applicant.email] and applicant.unique_user_id in mail.outbox[-1].body
    assert EmailOtp.objects.count() == otps_before  # no OTP required (FR-TEAM-12)


@pytest.mark.srs("FR-TEAM-12", "FR-TEAM-8a", "AT-ACC-20")
def test_AT_ACC_20_an_approved_external_account_has_passed_both_gates(sent):
    applicant = _verified_applicant(sent)
    _decide(_admin_api(), applicant, "APPROVE", sent=sent)
    trail = list(
        AuditLog.objects.filter(participant=applicant)
        .order_by("created_at", "id")
        .values_list("action", flat=True)
    )
    assert trail.index(AuditAction.OTP_VERIFIED) < trail.index(
        AuditAction.APPROVED
    )  # email first, then Admin
    api = Api()
    assert api.login(applicant.email).status_code == 200
    refused(api.get("/api/admin/config"), 403, "FORBIDDEN")  # past the gate: only the role check remains


@pytest.mark.srs("FR-TEAM-13", "FR-TEAM-14", "AT-ACC-12")
def test_AT_ACC_12_rejection_emails_the_reason_and_the_applicant_may_reapply(sent):
    applicant = _verified_applicant(sent)
    _decide(_admin_api(), applicant, "REJECT", reason="The ID card is unreadable", sent=sent)
    applicant.refresh_from_db()
    assert applicant.state == AccountState.REJECTED and applicant.unique_user_id is None
    assert "The ID card is unreadable" in mail.outbox[-1].body and mail.outbox[-1].to == [applicant.email]
    # OD-12 (b): reapply with the same email and current password; back to the queue, email already proven.
    response = sent(lambda: _submit(Api(), _form(applicant.email, document=PDF, city="Nashik")))
    assert response.status_code == 201 and response.json()["account"]["state"] == "PENDING_APPROVAL"
    applicant.refresh_from_db()
    assert (applicant.state, applicant.city) == (AccountState.PENDING_APPROVAL, "Nashik")
    assert applicant.id_document_ref.endswith(".pdf") and applicant.approval_reason == ""
    assert _admin_api().get(QUEUE_URL).json()["count"] == 1


def test_a_reapplication_with_the_wrong_password_gets_the_ordinary_email_taken_refusal(sent):
    applicant = _verified_applicant(sent)
    _decide(_admin_api(), applicant, "REJECT", sent=sent)
    body = refused(
        _submit(Api(), _form(applicant.email, password="another password")), 400, "VALIDATION_FAILED"
    )
    assert body["errors"] == {"email": "An account with this email already exists."}
    assert Account.objects.get(pk=applicant.pk).state == AccountState.REJECTED


@pytest.mark.srs("FR-TEAM-14")
@pytest.mark.parametrize("decision", ["APPROVE", "REJECT"])
def test_every_decision_is_audited_with_admin_decision_reason_and_time(decision, sent):
    applicant = _verified_applicant(sent)
    admin = _admin_api()
    _decide(admin, applicant, decision, reason="Reviewed", sent=sent)
    action = AuditAction.APPROVED if decision == "APPROVE" else AuditAction.REJECTED
    entry = AuditLog.objects.get(action=action)
    assert entry.actor.role == Role.ADMIN and entry.reason == "Reviewed" and entry.created_at is not None
    assert (entry.participant, entry.previous_status) == (applicant, AccountState.PENDING_APPROVAL)


@pytest.mark.parametrize(
    "body",
    [{"decision": "APPROVE"}, {"decision": "APPROVE", "reason": " "}, {"decision": "MAYBE", "reason": "x"}],
)
def test_a_decision_needs_a_valid_decision_and_a_reason(body, sent):
    applicant = _verified_applicant(sent)
    refused(
        _admin_api().post(f"/api/admin/accounts/external/{applicant.pk}/decision", body),
        400,
        "VALIDATION_FAILED",
    )
    assert Account.objects.get(pk=applicant.pk).state == AccountState.PENDING_APPROVAL


def test_only_a_pending_external_application_can_be_decided(sent):
    admin = _admin_api()
    applicant = _verified_applicant(sent)
    _decide(admin, applicant, "APPROVE", sent=sent)
    refused(_decide(admin, applicant, "REJECT"), 400, "VALIDATION_FAILED")  # already decided
    nmims = account(sap="70011112222")
    refused(_decide(admin, nmims, "APPROVE"), 404, "NOT_FOUND")
    assert Account.objects.get(pk=applicant.pk).state == AccountState.ACTIVE


# --- Concurrent decisions: the account row is locked (two connections) --------------------------------------


INSERT_PROBE = (
    "INSERT INTO accounts_account (password, role, participant_type, state, full_name, email, mobile,"
    " institution_name, city, programme, year_of_study, security_state, approval_reason, created_at,"
    " updated_at, consent_version, id_document_ref)"
    " VALUES ('!', %s, %s, %s, 'Race', %s, '', '', '', '', '', 'NONE', '', now(), now(), '', '') RETURNING id"
)


def _params() -> dict:
    db = connection.settings_dict
    return {
        k: db[v]
        for k, v in [
            ("host", "HOST"),
            ("port", "PORT"),
            ("dbname", "NAME"),
            ("user", "USER"),
            ("password", "PASSWORD"),
        ]
    }  # noqa: E501


def test_a_decision_waits_for_a_concurrent_one_and_then_refuses_the_application_it_no_longer_finds_pending():
    from apps.accounts.services import approval

    observer = connect_guarded(**_params(), autocommit=True)
    holder = connect_guarded(**_params())
    for conn in (observer, holder):
        conn.execute("SET lock_timeout = '10s'")
    holder.commit()
    ids = []
    try:
        for email, role in [
            ("race-admin@example.com", "ADMIN"),
            ("race-applicant@example.com", "PARTICIPANT"),
        ]:
            kind, state = ("STAFF", "ACTIVE") if role == "ADMIN" else ("EXTERNAL", "PENDING_APPROVAL")
            ids.append(observer.execute(INSERT_PROBE, [role, kind, state, email]).fetchone()[0])
        admin_id, applicant_id = ids
        holder.execute("SELECT id FROM accounts_account WHERE id = %s FOR UPDATE", [applicant_id])
        outcome: dict = {}

        def worker():
            try:
                admin = Account.objects.get(pk=admin_id)
                approval.decide(applicant_id, approve=True, reason="Race", admin=admin, source_address=None)
                outcome["result"] = "approved"
            except ApiError as exc:
                outcome["result"] = exc.code
            finally:
                connections.close_all()

        thread = threading.Thread(target=worker)
        thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            waiting = observer.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = %s",
                [connection.settings_dict["NAME"]],
            ).fetchone()[0]
            if waiting:
                break
            time.sleep(0.05)
        assert waiting, "the decision did not wait for the row lock"
        holder.execute("UPDATE accounts_account SET state = 'REJECTED' WHERE id = %s", [applicant_id])
        holder.commit()  # the other decision wins
        thread.join(15)
        assert outcome == {"result": "VALIDATION_FAILED"}
        audits = observer.execute(
            "SELECT count(*) FROM audit_auditlog WHERE participant_id = %s", [applicant_id]
        )
        assert audits.fetchone()[0] == 0  # the refused decision wrote nothing
    finally:
        holder.rollback()
        for account_id in reversed(ids):
            observer.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])
        holder.close()
        observer.close()


# --- A concurrent duplicate at the insert (Milestone A, R7) -------------------------------------------------


def _racing_create(monkeypatch, *, email_duplicate: bool):
    """Make the insert fail the way a concurrent request that committed first would: a real duplicate email,
    or a real database refusal that is not a duplicate (an ACTIVE participant without a Unique User ID)."""
    real = Account.objects.create_account

    def racing(email, **kwargs):
        if email_duplicate:
            real(
                email,
                password=PASSWORD,
                full_name="Earlier",
                role=Role.PARTICIPANT,
                participant_type=ParticipantType.EXTERNAL,
                state=AccountState.PENDING_OTP,
            )
            return real(email, **kwargs)  # the real unique violation, with its real constraint name
        Account(  # not a duplicate: a check constraint
            email="check@college.test",
            full_name="x",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.EXTERNAL,
            state=AccountState.ACTIVE,
        ).save()

    monkeypatch.setattr(Account.objects, "create_account", racing)


@pytest.mark.srs("FR-TEAM-8", scope="infrastructure")
@pytest.mark.parametrize("email", ["ravi@college.test", "Ravi@college.test"])
def test_a_concurrent_duplicate_email_at_external_signup_is_the_email_field_error_and_the_document_is_deleted(
    monkeypatch, private_root, email
):
    _racing_create(monkeypatch, email_duplicate=True)
    accounts, logs = Account.objects.count(), AuditLog.objects.count()
    body = refused(_submit(Api(), _form(email)), 400, "VALIDATION_FAILED")
    assert list(body["errors"]) == ["email"]
    assert _stored_files(private_root) == []  # the document nothing refers to is gone
    assert Account.objects.count() == accounts and AuditLog.objects.count() == logs
    assert not mail.outbox


@pytest.mark.srs("FR-TEAM-8", scope="infrastructure")
def test_the_external_signup_duplicate_error_is_the_one_the_serializer_gives(monkeypatch, private_root):
    api = Api()
    existing = Account.objects.create_account(
        "ravi@college.test",
        password=PASSWORD,
        full_name="Earlier",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.EXTERNAL,
        state=AccountState.PENDING_OTP,
    )
    ordinary = refused(_submit(api, _form(email=existing.email)), 400, "VALIDATION_FAILED")["errors"]
    monkeypatch.undo()
    _racing_create(monkeypatch, email_duplicate=True)
    raced = refused(_submit(Api(), _form(email="other@college.test")), 400, "VALIDATION_FAILED")["errors"]
    assert raced == ordinary  # no way to tell a lost race from an ordinary duplicate


@pytest.mark.srs("FR-TEAM-8", scope="infrastructure")
def test_a_non_duplicate_integrity_error_at_external_signup_is_a_server_error_and_the_document_is_deleted(
    monkeypatch, private_root
):
    _racing_create(monkeypatch, email_duplicate=False)
    accounts = Account.objects.count()
    refused(_submit(Api(), _form()), 500, "SERVER_ERROR")
    assert _stored_files(private_root) == [] and Account.objects.count() == accounts
