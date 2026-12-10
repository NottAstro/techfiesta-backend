"""Stale credential emails (Milestone A, F1 / R1-R4; Phase 2 Task 10 remediation).

A setup-link or OTP email that is retried after the account or a newer request moved on must neither mint nor
send a credential: the worker refuses it (`FAILED` / `not-current`, no attempt used), and a business operation
that supersedes pending credential emails marks them `FAILED` / `cancelled` itself.

FR-RBAC-14a-14d (setup link), FR-TEAM-15n (reset eligibility), FR-DATA-25/26 (OTPs, one live), FR-CNT-14
(every email's outcome is recorded), NFR-SEC-2 (suspension). The worker-versus-business races on two
connections are in `backend/tests_committed/`; these tests prove each rule on one connection.
"""

from __future__ import annotations

import json
import re
import smtplib
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts import credentials, passwords
from apps.accounts.models import (
    AccountState,
    CredentialKind,
    CredentialSetupToken,
    EmailOtp,
    OtpPurpose,
    PasswordResetToken,
    Role,
    SecurityState,
)
from apps.accounts.services import first_admin, staff_accounts, staff_credentials
from apps.accounts.services import password as password_service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications import service
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.service import queue_email
from apps.notifications.tasks import retry_pending_emails
from apps.notifications.templates import Template
from tests.accounts.auth_api import PASSWORD, Api, account, refused
from tests.db_guard import connect_guarded

pytestmark = pytest.mark.django_db
CID = uuid.UUID(int=21)
NEW = "a brand new password"
SETUP = "/api/auth/password/setup"
RESET_PURPOSE = OtpPurpose.PASSWORD_RESET

PENDING_SETUP = SecurityState.PENDING_PASSWORD_SETUP
NONE_, MUST_CHANGE, FORCE = (
    SecurityState.NONE,
    SecurityState.MUST_CHANGE_PASSWORD,
    SecurityState.FORCE_PASSWORD_RESET,
)


@pytest.fixture(autouse=True)
def no_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)


def deliver(email_id: int, *, now=None):
    """`service.deliver` one second later than the process clock says: a queued row is due from the database's
    `now()` at the transaction start, and this process's clock lags it by up to a tick (about 15.6 ms on
    Windows), so a delivery attempted at once could find its own row "not yet due"."""
    return service.deliver(email_id, now=now or timezone.now() + timedelta(seconds=1))


def _admin() -> Api:
    api = Api()
    assert api.login(account(role=Role.ADMIN).email).status_code == 200
    return api


def _queue(target, template, *, purpose: str = "", trigger: str = "test.trigger") -> EmailLog:
    with transaction.atomic():
        return queue_email(template, account=target, trigger=trigger, correlation_id=CID, purpose=purpose)


def _setup_row(target) -> EmailLog:
    return _queue(target, Template.STAFF_SETUP_LINK)


def _reset_row(target) -> EmailLog:
    return _queue(target, Template.RESET_OTP, purpose=RESET_PURPOSE)


def _issue(api: Api, target, mechanism: str):
    return api.post(f"/api/admin/accounts/{target.pk}/credential-setup", {"mechanism": mechanism})


def _reload(row: EmailLog) -> EmailLog:
    row.refresh_from_db()
    return row


def _nothing_minted_or_sent(tokens_before: int = 0) -> None:
    assert mail.outbox == []
    assert CredentialSetupToken.objects.count() == tokens_before and not EmailOtp.objects.exists()


def _refused_as_not_current(row: EmailLog) -> None:
    tokens_before = CredentialSetupToken.objects.count()
    assert deliver(row.pk) == EmailState.FAILED
    row = _reload(row)
    assert (row.state, row.last_error, row.attempts, row.sent_at) == (
        EmailState.FAILED,
        service.NOT_CURRENT,
        0,
        None,
    )
    assert deliver(row.pk) is None  # final: never retried
    assert row.pk not in service.due_email_ids(now=timezone.now() + timedelta(days=1))
    _nothing_minted_or_sent(tokens_before)


def _cancelled(row: EmailLog) -> None:
    tokens_before = CredentialSetupToken.objects.count()
    row = _reload(row)
    assert (row.state, row.last_error, row.attempts, row.sent_at) == (
        EmailState.FAILED,
        service.CANCELLED,
        0,
        None,
    )
    assert deliver(row.pk) is None  # the worker no longer sees it
    _nothing_minted_or_sent(tokens_before)


def _link(body_index: int = -1) -> str:
    return re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[body_index].body).group(1)


# --- The markers --------------------------------------------------------------------------------------------


def test_the_markers_cannot_collide_with_the_exception_class_name_a_delivery_failure_records():
    assert (service.NOT_CURRENT, service.CANCELLED) == ("not-current", "cancelled")
    assert not service.NOT_CURRENT.isidentifier()  # a hyphen: no class is ever named so
    assert service.CANCELLED[0].islower()  # exception classes are CapWords


# --- The worker's eligibility rule, per template and account state ------------------------------------------


@pytest.mark.srs("FR-RBAC-14c", "FR-RBAC-14d", "FR-CNT-14", scope="infrastructure")
@pytest.mark.parametrize(
    ("state", "security", "current"),
    [
        (AccountState.ACTIVE, PENDING_SETUP, True),
        (AccountState.ACTIVE, NONE_, False),  # setup completed meanwhile
        (AccountState.ACTIVE, MUST_CHANGE, False),  # a temporary password was issued meanwhile
        (AccountState.ACTIVE, FORCE, False),
        (AccountState.SUSPENDED, PENDING_SETUP, False),  # suspended (and perhaps reinstated) meanwhile
    ],
)
def test_a_setup_link_email_is_current_only_for_an_active_staff_account_pending_setup(
    state, security, current
):
    staff = account(role=Role.VOLUNTEER, state=state, security=security)
    row = _setup_row(staff)
    if not current:
        _refused_as_not_current(row)
        return
    assert deliver(row.pk) == EmailState.SENT
    assert (
        _link()
        and CredentialSetupToken.objects.filter(account=staff, kind=CredentialKind.SETUP_LINK).count() == 1
    )


@pytest.mark.srs("FR-TEAM-15n", "FR-TEAM-15c", "FR-CNT-14", scope="infrastructure")
@pytest.mark.parametrize(
    ("state", "security", "current"),
    [
        (AccountState.ACTIVE, NONE_, True),
        (AccountState.ACTIVE, MUST_CHANGE, True),  # SD-66: a restricted account may reset
        (AccountState.ACTIVE, FORCE, True),
        (AccountState.ACTIVE, PENDING_SETUP, False),  # IMP-20: its setup link is reissued instead
        (AccountState.SUSPENDED, NONE_, False),  # FR-TEAM-15n
        (AccountState.PENDING_OTP, NONE_, False),
    ],
)
def test_a_reset_otp_email_is_current_only_for_an_account_that_may_reset(state, security, current):
    person = account(
        role=Role.VOLUNTEER if state != AccountState.PENDING_OTP else Role.PARTICIPANT,
        state=state,
        security=security,
    )
    row = _reset_row(person)
    if not current:
        _refused_as_not_current(row)
        return
    assert deliver(row.pk) == EmailState.SENT
    assert EmailOtp.objects.get(account=person).purpose == RESET_PURPOSE


@pytest.mark.srs("FR-TEAM-4", "FR-CNT-14", scope="infrastructure")
@pytest.mark.parametrize(
    ("state", "current"), [(AccountState.PENDING_OTP, True), (AccountState.ACTIVE, False)]
)
def test_a_signup_otp_email_is_current_only_while_the_account_awaits_its_otp(state, current):
    applicant = account(state=state)
    row = _queue(applicant, Template.SIGNUP_OTP, purpose=OtpPurpose.SIGNUP_VERIFICATION)
    if not current:
        _refused_as_not_current(row)
        return
    assert deliver(row.pk) == EmailState.SENT and EmailOtp.objects.filter(account=applicant).count() == 1


# --- Profile OTP emails (Task 12; replaces the "never current" rule) ---------------------------------------

PROFILE = Template.PROFILE_OTP
NEW_ADDRESS = "fresh.address@example.com"


def _pending(person, field: str, value: str):
    from apps.accounts.models import PendingProfileChange

    return PendingProfileChange.objects.create(account=person, field=field, new_value=value)


def _profile_row(person, purpose, recipient: str | None = None) -> EmailLog:
    with transaction.atomic():
        return queue_email(
            PROFILE,
            account=person,
            trigger="profile.test",
            correlation_id=CID,
            purpose=purpose,
            recipient=recipient,
        )


@pytest.mark.srs("FR-TEAM-50", "OD-28", "FR-CNT-14", scope="infrastructure")
def test_an_email_change_otp_is_current_for_the_new_address_and_an_sap_change_otp_for_the_registered_one():
    person = account(sap="70011112222")
    _pending(person, "EMAIL", NEW_ADDRESS)
    _pending(person, "SAP", "70099998888")
    email_row = _profile_row(person, OtpPurpose.EMAIL_CHANGE, NEW_ADDRESS)
    sap_row = _profile_row(person, OtpPurpose.SAP_CHANGE)
    assert deliver(email_row.pk) == EmailState.SENT and deliver(sap_row.pk) == EmailState.SENT
    assert [m.to for m in mail.outbox] == [[NEW_ADDRESS], [person.email]]
    assert sorted(EmailOtp.objects.filter(account=person).values_list("purpose", flat=True)) == [
        "EMAIL_CHANGE",
        "SAP_CHANGE",
    ]


@pytest.mark.srs("FR-TEAM-50", "OD-28", "FR-CNT-14", scope="infrastructure")
@pytest.mark.parametrize(
    ("purpose", "field", "recipient"),
    [
        (OtpPurpose.EMAIL_CHANGE, "EMAIL", "old.registered@example.com"),  # to the wrong address
        (OtpPurpose.SAP_CHANGE, "SAP", NEW_ADDRESS),  # a SAP code to anything but the registered address
        (OtpPurpose.EMAIL_CHANGE, "SAP", NEW_ADDRESS),  # no pending EMAIL change
        (OtpPurpose.PASSWORD_RESET, "EMAIL", NEW_ADDRESS),  # a purpose that is not a profile purpose
        (OtpPurpose.SIGNUP_VERIFICATION, "EMAIL", NEW_ADDRESS),
    ],
)
def test_a_profile_otp_email_to_the_wrong_address_or_without_its_pending_change_is_refused(
    purpose, field, recipient
):
    person = account(sap="70011112222")
    _pending(person, field, NEW_ADDRESS if field == "EMAIL" else "70099998888")
    _refused_as_not_current(_profile_row(person, purpose, recipient))


@pytest.mark.srs("FR-TEAM-50", "FR-CNT-14", scope="infrastructure")
def test_a_profile_otp_email_without_any_pending_change_or_after_it_was_confirmed_is_refused():
    from apps.accounts.models import PendingProfileChange

    person = account(sap="70011112222")
    _refused_as_not_current(_profile_row(person, OtpPurpose.EMAIL_CHANGE, NEW_ADDRESS))
    pending = _pending(person, "EMAIL", NEW_ADDRESS)
    row = _profile_row(person, OtpPurpose.EMAIL_CHANGE, NEW_ADDRESS)
    PendingProfileChange.objects.filter(pk=pending.pk).update(consumed_at=timezone.now())
    _refused_as_not_current(row)


@pytest.mark.srs("FR-TEAM-50", "FR-CNT-14", scope="infrastructure")
@pytest.mark.parametrize(
    ("state", "security", "current"),
    [
        (AccountState.ACTIVE, NONE_, True),
        (AccountState.ACTIVE, MUST_CHANGE, False),
        (AccountState.ACTIVE, FORCE, False),
        (AccountState.SUSPENDED, NONE_, False),
        (AccountState.PENDING_APPROVAL, NONE_, False),
    ],
)
def test_a_profile_otp_email_is_current_only_for_an_active_account_with_no_security_state(
    state, security, current
):
    person = account(sap="70011112222", state=state, security=security)
    _pending(person, "EMAIL", NEW_ADDRESS)
    row = _profile_row(person, OtpPurpose.EMAIL_CHANGE, NEW_ADDRESS)
    if not current:
        _refused_as_not_current(row)
    else:
        assert deliver(row.pk) == EmailState.SENT


@pytest.mark.srs("FR-TEAM-50", "FR-DATA-26", "FR-CNT-14", scope="infrastructure")
def test_an_older_profile_otp_email_is_refused_once_a_newer_one_for_its_purpose_exists():
    person = account(sap="70011112222")
    _pending(person, "EMAIL", NEW_ADDRESS)
    older = _profile_row(person, OtpPurpose.EMAIL_CHANGE, NEW_ADDRESS)
    newer = _profile_row(person, OtpPurpose.EMAIL_CHANGE, NEW_ADDRESS)
    other_purpose = _profile_row(person, OtpPurpose.SAP_CHANGE)  # another purpose does not make it stale
    _refused_as_not_current(older)
    assert deliver(newer.pk) == EmailState.SENT
    assert other_purpose.pk > newer.pk


# --- The newest request wins --------------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14c", "FR-DATA-26", "FR-CNT-14", scope="infrastructure")
def test_an_older_setup_link_email_is_refused_once_a_newer_one_exists_and_the_newer_is_sent():
    staff = account(role=Role.VOLUNTEER, security=PENDING_SETUP)
    older, newer = _setup_row(staff), _setup_row(staff)
    _refused_as_not_current(older)
    assert deliver(newer.pk) == EmailState.SENT
    assert len(mail.outbox) == 1 and CredentialSetupToken.objects.filter(account=staff).count() == 1


@pytest.mark.srs("FR-DATA-26", "NFR-SEC-9", scope="infrastructure")
def test_a_delayed_older_otp_cannot_supersede_a_newer_live_code():
    person = account(role=Role.VOLUNTEER)
    older, newer = _reset_row(person), _reset_row(person)
    assert deliver(newer.pk) == EmailState.SENT
    live_code = re.search(r"code is: (\d{6})", mail.outbox[0].body).group(1)
    mail.outbox.clear()
    assert deliver(older.pk) == EmailState.FAILED  # the sweep reaches the older one late
    assert _reload(older).last_error == service.NOT_CURRENT and mail.outbox == []
    # The newer code still works: the older email minted nothing and so replaced nothing.
    assert credentials.verify_otp(person, RESET_PURPOSE, live_code, consume=False).account_id == person.pk


def test_only_an_email_of_the_same_template_and_purpose_makes_another_stale():
    person = account(role=Role.VOLUNTEER)
    reset = _reset_row(person)
    _queue(person, Template.PASSWORD_CHANGED)  # a later email of another template
    _queue(person, Template.SIGNUP_OTP, purpose=OtpPurpose.SIGNUP_VERIFICATION)
    assert deliver(reset.pk) == EmailState.SENT


@pytest.mark.srs("FR-RBAC-14c", "FR-CNT-14", scope="infrastructure")
def test_a_delayed_retry_after_a_newer_link_was_requested_is_refused_without_using_an_attempt(monkeypatch):
    staff = account(role=Role.VOLUNTEER, security=PENDING_SETUP)
    first = _setup_row(staff)
    now = timezone.now() + timedelta(seconds=1)

    def reject(self, fail_silently=False):
        raise smtplib.SMTPException("451 try later")

    with monkeypatch.context() as patch:
        patch.setattr("django.core.mail.EmailMessage.send", reject)
        assert deliver(first.pk, now=now) == EmailState.PENDING  # the first attempt failed: retry in 1 minute
    first = _reload(first)
    assert (first.attempts, first.last_error) == (1, "SMTPException")
    assert not CredentialSetupToken.objects.exists()  # the unsent link was rolled back with the email
    _setup_row(staff)  # the Admin asked for a new link while the first waited
    assert deliver(first.pk, now=now + timedelta(minutes=2)) == EmailState.FAILED
    first = _reload(first)
    assert (first.state, first.last_error, first.attempts) == (EmailState.FAILED, service.NOT_CURRENT, 1)
    _nothing_minted_or_sent()


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_a_not_current_email_is_recorded_and_the_sweep_leaves_it_alone():
    staff = account(role=Role.VOLUNTEER, security=NONE_)
    row = _setup_row(staff)
    EmailLog.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))
    assert retry_pending_emails.apply().get() == 1  # the sweep delivered (refused) it
    row = _reload(row)
    assert (row.state, row.last_error) == (EmailState.FAILED, service.NOT_CURRENT)
    assert retry_pending_emails.apply().get() == 0
    _nothing_minted_or_sent()


# --- Rendering uses the locked account, and the helpers check for themselves --------------------------------


@pytest.mark.srs("FR-DATA-25", scope="infrastructure")
def test_the_minting_helpers_refuse_a_stale_email_themselves():
    staff = account(role=Role.VOLUNTEER, security=NONE_)
    row = _setup_row(staff)
    with pytest.raises(service.CredentialNotCurrent):
        credentials.mint_setup_link_for_email(row)
    other = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    with pytest.raises(service.CredentialNotCurrent):
        credentials.mint_otp_for_email(_reset_row(other))
    _nothing_minted_or_sent()


# --- Cancellation at the source (R4) ------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14c", scope="infrastructure")
def test_requesting_a_new_setup_link_cancels_the_pending_older_email_and_the_new_one_works():
    admin, staff = _admin(), account(role=Role.VOLUNTEER)
    assert _issue(admin, staff, "SETUP_LINK").status_code == 200
    assert _issue(admin, staff, "SETUP_LINK").status_code == 200
    older, newer = EmailLog.objects.filter(account=staff, template=Template.STAFF_SETUP_LINK).order_by("pk")
    _cancelled(older)
    assert _reload(newer).state == EmailState.PENDING
    assert deliver(newer.pk) == EmailState.SENT
    assert (
        Api()
        .post(SETUP, {"setup_token": _link(), "new_password": NEW, "new_password_confirm": NEW})
        .status_code
        == 200
    )


@pytest.mark.srs("FR-RBAC-14e", "FR-RBAC-14i", scope="infrastructure")
def test_a_temporary_password_cancels_the_queued_setup_email_and_the_account_is_not_pending():
    admin, staff = _admin(), account(role=Role.VOLUNTEER)
    assert _issue(admin, staff, "SETUP_LINK").status_code == 200
    queued = EmailLog.objects.get(account=staff, template=Template.STAFF_SETUP_LINK)
    other = _setup_row(account(role=Role.VOLUNTEER, security=PENDING_SETUP))  # another account's email
    changed = _queue(staff, Template.PASSWORD_CHANGED)  # not a credential email
    assert _issue(admin, staff, "TEMPORARY_PASSWORD").status_code == 200
    _cancelled(queued)
    staff.refresh_from_db()
    assert staff.security_state == MUST_CHANGE
    assert _reload(other).state == EmailState.PENDING and _reload(changed).state == EmailState.PENDING


@pytest.mark.srs("FR-RBAC-14b", "FR-RBAC-14d", scope="infrastructure")
def test_completing_setup_cancels_a_still_queued_setup_email():
    admin, staff = _admin(), account(role=Role.VOLUNTEER)
    assert _issue(admin, staff, "SETUP_LINK").status_code == 200
    queued = EmailLog.objects.get(account=staff, template=Template.STAFF_SETUP_LINK)
    token, _ = credentials.issue_setup_token(staff)  # the link of an earlier email, still unused
    body = {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW}
    assert Api().post(SETUP, body).status_code == 200
    _cancelled(queued)


@pytest.mark.srs("NFR-SEC-2", "FR-RBAC-14c", scope="infrastructure")
def test_suspension_cancels_a_queued_setup_email_and_reinstatement_does_not_revive_it():
    admin, staff = _admin(), account(role=Role.VOLUNTEER)
    assert _issue(admin, staff, "SETUP_LINK").status_code == 200
    queued = EmailLog.objects.get(account=staff, template=Template.STAFF_SETUP_LINK)
    assert (
        admin.post(f"/api/admin/accounts/{staff.pk}/suspend", {"reason": "Policy breach"}).status_code == 200
    )
    assert _reload(queued).last_error == service.CANCELLED
    assert admin.post(f"/api/admin/accounts/{staff.pk}/reinstate", {"reason": "Cleared"}).status_code == 200
    staff.refresh_from_db()
    assert (staff.state, staff.security_state) == (AccountState.ACTIVE, PENDING_SETUP)  # eligible again...
    _cancelled(queued)  # ...but the old email stays dead, so the old request mints nothing
    assert _issue(admin, staff, "SETUP_LINK").status_code == 200  # a fresh request works
    fresh = EmailLog.objects.filter(account=staff, template=Template.STAFF_SETUP_LINK).latest("pk")
    assert deliver(fresh.pk) == EmailState.SENT


@pytest.mark.srs("NFR-SEC-2", "FR-TEAM-15n", scope="infrastructure")
def test_suspension_cancels_a_queued_reset_otp_even_when_no_credential_was_live_and_audit_is_unchanged():
    admin, person = _admin(), account(role=Role.VOLUNTEER)
    assert Api().post("/api/auth/password/reset/request", {"id": person.email}).status_code == 200
    queued = EmailLog.objects.get(account=person, template=Template.RESET_OTP)
    assert queued.state == EmailState.PENDING and not EmailOtp.objects.exists()  # nothing live to revoke
    assert (
        admin.post(f"/api/admin/accounts/{person.pk}/suspend", {"reason": "Policy breach"}).status_code == 200
    )
    audit = AuditLog.objects.get(
        target_type="account", target_id=str(person.pk), action=AuditAction.ACCOUNT_SUSPENDED
    )
    assert audit.metadata == {"revoked": []}  # cancelling emails adds nothing to the audit list
    assert admin.post(f"/api/admin/accounts/{person.pk}/reinstate", {"reason": "Cleared"}).status_code == 200
    _cancelled(queued)


@pytest.mark.srs("FR-TEAM-15n", "FR-RBAC-14d", scope="infrastructure")
def test_issuing_a_setup_link_cancels_a_queued_reset_otp_for_the_account():
    admin, staff = _admin(), account(role=Role.VOLUNTEER)
    assert Api().post("/api/auth/password/reset/request", {"id": staff.email}).status_code == 200
    queued = EmailLog.objects.get(account=staff, template=Template.RESET_OTP)
    assert _issue(admin, staff, "SETUP_LINK").status_code == 200
    _cancelled(queued)


def test_the_password_writer_and_state_setter_cancel_pending_setup_and_reset_emails_only():
    staff = account(role=Role.VOLUNTEER)
    reset, setup = _reset_row(staff), _setup_row(staff)
    signup = _queue(staff, Template.SIGNUP_OTP, purpose=OtpPurpose.SIGNUP_VERIFICATION)
    changed = _queue(staff, Template.PASSWORD_CHANGED)
    passwords.set_security_state(staff, FORCE, actor=staff, reason="x", correlation_id=CID)
    assert (_reload(reset).last_error, _reload(setup).last_error) == (service.CANCELLED, service.CANCELLED)
    assert (_reload(signup).state, _reload(changed).state) == (EmailState.PENDING, EmailState.PENDING)

    reset2 = _reset_row(staff)
    passwords.write_password(
        staff, NEW, mechanism=passwords.Mechanism.CHANGE, actor=staff, correlation_id=CID
    )
    assert _reload(reset2).last_error == service.CANCELLED
    assert _reload(signup).state == EmailState.PENDING  # the password change is not about a signup code


def test_cancellation_marks_pending_credential_rows_of_one_account_failed_and_keeps_attempts():
    staff, other = account(role=Role.VOLUNTEER), account(role=Role.VOLUNTEER)
    mine, theirs = _reset_row(staff), _reset_row(other)
    EmailLog.objects.filter(pk=mine.pk).update(attempts=2)
    sent_already = _queue(staff, Template.RESET_OTP, purpose=RESET_PURPOSE)
    EmailLog.objects.filter(pk=sent_already.pk).update(state=EmailState.SENT)
    with transaction.atomic():
        assert service.cancel_pending_credential_emails(staff) == 1
    mine = _reload(mine)
    assert (mine.state, mine.last_error, mine.attempts) == (EmailState.FAILED, service.CANCELLED, 2)
    assert _reload(theirs).state == EmailState.PENDING and _reload(sent_already).state == EmailState.SENT


def test_cancellation_refuses_to_run_outside_a_transaction(monkeypatch):
    from types import SimpleNamespace

    staff = account(role=Role.VOLUNTEER)
    monkeypatch.setattr(service, "connection", SimpleNamespace(in_atomic_block=False))
    with pytest.raises(service.NotInTransaction):
        service.cancel_pending_credential_emails(staff)


# --- Rollback: a failed business transaction cancels nothing (scenarios 9 and 10) ---------------------------


def _broken(*args, **kwargs):
    raise RuntimeError("audit store down")


@pytest.mark.srs("NFR-SEC-2", "FR-RBAC-14c", scope="infrastructure")
def test_a_failed_suspension_leaves_every_pending_email_and_credential_untouched(monkeypatch):
    admin, staff = _admin(), account(role=Role.VOLUNTEER, security=PENDING_SETUP)
    setup, reset = _setup_row(staff), _reset_row(staff)
    link, _ = credentials.issue_setup_token(staff)
    credentials.issue_otp(staff, RESET_PURPOSE)
    credentials.issue_reset_token(staff)
    monkeypatch.setattr(staff_accounts.audit, "record", _broken)
    refused(admin.post(f"/api/admin/accounts/{staff.pk}/suspend", {"reason": "x"}), 500, "SERVER_ERROR")
    staff.refresh_from_db()
    assert staff.state == AccountState.ACTIVE
    assert (_reload(setup).state, _reload(reset).state) == (EmailState.PENDING, EmailState.PENDING)
    assert CredentialSetupToken.objects.get(account=staff).superseded_at is None
    assert credentials.find_setup_token(link).consumed_at is None
    assert EmailOtp.objects.get(account=staff).consumed_at is None
    assert PasswordResetToken.objects.get(account=staff).consumed_at is None


@pytest.mark.srs("FR-RBAC-14e", "FR-RBAC-14h", scope="infrastructure")
def test_a_failed_temporary_password_issue_leaves_the_pending_setup_email_and_link_alone(monkeypatch):
    admin, staff = _admin(), account(role=Role.VOLUNTEER, security=PENDING_SETUP)
    queued = _setup_row(staff)
    link, _ = credentials.issue_setup_token(staff)
    monkeypatch.setattr(passwords.audit, "record", _broken)
    refused(_issue(admin, staff, "TEMPORARY_PASSWORD"), 500, "SERVER_ERROR")
    staff.refresh_from_db()
    assert staff.security_state == PENDING_SETUP and staff.check_password(PASSWORD)
    assert _reload(queued).state == EmailState.PENDING
    assert credentials.find_setup_token(link).superseded_at is None
    assert not CredentialSetupToken.objects.filter(kind=CredentialKind.TEMPORARY_PASSWORD).exists()


@pytest.mark.srs("FR-RBAC-14c", "FR-RBAC-14m", scope="infrastructure")
def test_a_setup_link_reissue_whose_email_cannot_be_queued_cancels_nothing(monkeypatch):
    admin, staff = _admin(), account(role=Role.VOLUNTEER)
    assert _issue(admin, staff, "SETUP_LINK").status_code == 200
    older = EmailLog.objects.get(account=staff, template=Template.STAFF_SETUP_LINK)
    link, _ = credentials.issue_setup_token(staff)
    monkeypatch.setattr(staff_credentials, "queue_email", _broken)
    refused(_issue(admin, staff, "SETUP_LINK"), 500, "SERVER_ERROR")
    assert _reload(older).state == EmailState.PENDING  # the cancellation rolled back with the rest
    assert credentials.find_setup_token(link).superseded_at is None
    assert AuditLog.objects.filter(action=AuditAction.SETUP_LINK_ISSUED, target_id=str(staff.pk)).count() == 1


def test_a_failed_password_write_leaves_the_pending_reset_email_alone(monkeypatch):
    staff = account(role=Role.VOLUNTEER)
    queued = _reset_row(staff)
    monkeypatch.setattr(passwords.audit, "record", _broken)
    with pytest.raises(RuntimeError):
        passwords.write_password(
            staff, NEW, mechanism=passwords.Mechanism.CHANGE, actor=staff, correlation_id=CID
        )
    assert _reload(queued).state == EmailState.PENDING
    staff.refresh_from_db()
    assert staff.check_password(PASSWORD)


@pytest.mark.srs("FR-RBAC-14c", scope="infrastructure")
def test_a_first_admin_reissue_cancels_older_setup_emails_and_a_failed_one_cancels_nothing(monkeypatch):
    admin = account(role=Role.ADMIN, security=PENDING_SETUP)
    older = _setup_row(admin)
    monkeypatch.setattr(first_admin, "queue_email", _broken)
    with pytest.raises(RuntimeError):
        first_admin.reissue_setup_link(admin.email)
    assert _reload(older).state == EmailState.PENDING
    monkeypatch.undo()
    first_admin.reissue_setup_link(admin.email)
    _cancelled(older)
    assert EmailLog.objects.filter(account=admin, state=EmailState.PENDING).count() == 1


# --- A busy account is skipped, never waited for (R1) -------------------------------------------------------


INSERT_ACCOUNT = (
    "INSERT INTO accounts_account (password, role, participant_type, state, full_name, email, mobile,"
    " institution_name, city, programme, year_of_study, security_state, approval_reason, created_at,"
    " updated_at, consent_version, id_document_ref)"
    " VALUES ('!', 'VOLUNTEER', 'STAFF', 'ACTIVE', 'Busy', %s, '', '', '', '', '', 'NONE', '', now(), now(),"
    " '', '') RETURNING id"
)


def _params() -> dict:
    db = connection.settings_dict
    return {
        key: db[name]
        for key, name in [
            ("host", "HOST"),
            ("port", "PORT"),
            ("dbname", "NAME"),
            ("user", "USER"),
            ("password", "PASSWORD"),
        ]
    }


def _only_on_a_throwaway_database() -> None:
    """These tests commit rows through other connections: never on anything but the test database."""
    import os

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        name = cursor.fetchone()[0]
    assert name.startswith("test_"), f"refusing to commit to {name!r}: not a test database"
    assert name != os.environ.get("TF_DB_NAME"), "refusing to commit to the development database"


class _Rollback(Exception):
    pass


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_an_account_locked_by_another_transaction_leaves_the_email_pending_without_an_attempt():
    _only_on_a_throwaway_database()
    with connection.cursor() as cursor:  # a regression fails after 10 s instead of hanging the suite
        cursor.execute("SET LOCAL lock_timeout = '10s'")
    observer = connect_guarded(**_params(), autocommit=True)
    holder = connect_guarded(**_params())
    for conn in (observer, holder):
        conn.execute("SET lock_timeout = '10s'")
    holder.commit()
    email = f"busy-worker-{uuid.uuid4().hex}@example.com"
    account_id = observer.execute(INSERT_ACCOUNT, [email]).fetchone()[0]
    email_id = observer.execute(
        "INSERT INTO notifications_emaillog (recipient, template, trigger, purpose, state, attempts,"
        " next_attempt_at, last_error, correlation_id, created_at, account_id)"
        " VALUES (%s, 'reset_otp', 'probe', 'PASSWORD_RESET', 'PENDING', 0, now(), '',"
        " %s, now(), %s) RETURNING id",
        [email, uuid.uuid4(), account_id],
    ).fetchone()[0]
    try:
        # A business operation holds the account row (FOR UPDATE): the worker neither waits nor sends.
        holder.execute("SELECT id FROM accounts_account WHERE id = %s FOR UPDATE", [account_id])
        assert deliver(email_id) is None
        row = observer.execute(
            "SELECT state, attempts, last_error FROM notifications_emaillog WHERE id = %s", [email_id]
        ).fetchone()
        assert row == ("PENDING", 0, "") and mail.outbox == []
        holder.rollback()

        # A foreign-key insert elsewhere (EmailLog, audit, session) holds only FOR KEY SHARE on the account:
        # that must not stop the worker (it is why the lock is FOR NO KEY UPDATE, not FOR UPDATE).
        holder.execute("SELECT id FROM accounts_account WHERE id = %s FOR KEY SHARE", [account_id])
        outcome = {}
        try:
            with transaction.atomic():
                outcome["state"] = deliver(email_id)
                outcome["mails"] = len(mail.outbox)
                raise _Rollback  # release the worker's locks so the cleanup below cannot wait on them
        except _Rollback:
            pass
        assert outcome == {"state": EmailState.SENT, "mails": 1}
    finally:
        holder.rollback()
        observer.execute("DELETE FROM notifications_emaillog WHERE id = %s", [email_id])
        observer.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])
        holder.close()
        observer.close()


def test_the_audit_metadata_of_a_suspension_never_lists_cancelled_emails():
    admin, staff = _admin(), account(role=Role.VOLUNTEER, security=PENDING_SETUP)
    _setup_row(staff)
    credentials.issue_setup_token(staff)
    assert admin.post(f"/api/admin/accounts/{staff.pk}/suspend", {"reason": "x"}).status_code == 200
    entry = AuditLog.objects.get(
        target_type="account", target_id=str(staff.pk), action=AuditAction.ACCOUNT_SUSPENDED
    )
    assert entry.metadata == {"revoked": ["setup_link"]}
    assert "email" not in json.dumps(entry.metadata)
