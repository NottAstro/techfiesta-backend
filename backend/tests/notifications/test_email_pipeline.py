"""The email pipeline (Phase 2 Task 5).

FR-CNT-12 (email only), FR-CNT-13 (Phase 2 identity triggers), FR-CNT-14 (every email recorded with recipient,
template, trigger, timestamp and outcome), TB-47 (credentials minted in the worker), TB-65 (`EmailLog`
is the outbox), TB-68 (retry sweep). Emails go to Django's in-memory outbox; Celery runs eagerly in tests.
"""

from __future__ import annotations

import re
import smtplib
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.core import mail
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import (
    Account,
    AccountState,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    Role,
    SecurityState,
)
from apps.notifications import service
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.service import MAX_ATTEMPTS, NotInTransaction, queue_email
from apps.notifications.tasks import retry_pending_emails
from apps.notifications.templates import Template
from tests.db_guard import connect_guarded

pytestmark = pytest.mark.django_db
CID = uuid.UUID(int=7)


@pytest.fixture
def student() -> Account:
    return Account.objects.create_account(
        "student@example.com",
        password="correct horse battery staple",
        full_name="Asha Student",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.EXTERNAL,
        state=AccountState.PENDING_OTP,
    )


def deliver(email_id: int, *, now=None):
    """`service.deliver`, one second later than the process clock says. A queued row is due from the DB
    `now()` at the transaction start, and this process's clock lags the database's by up to a tick (about
    15.6 ms on Windows), so a delivery attempted at once could find its own row "not yet due"."""
    return service.deliver(email_id, now=now or timezone.now() + timedelta(seconds=1))


def _due_a_second_ago(row) -> None:
    """The sweep reads the process clock, which can lag the database's `now()` that dated the row."""
    EmailLog.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))


def _activate(account) -> None:
    account.state = AccountState.ACTIVE
    account.unique_user_id = "TF26-00000099"  # an active participant holds a unique user ID
    account.save(update_fields=["state", "unique_user_id"])


def _queue(account, template=Template.PASSWORD_CHANGED, **kwargs) -> EmailLog:
    with transaction.atomic():
        return queue_email(template, account=account, trigger="test.trigger", correlation_id=CID, **kwargs)


def _failing_send(monkeypatch, exc=None):
    def fail(self, fail_silently=False):
        raise exc or smtplib.SMTPException("550 rejected for student@example.com code 123456")

    monkeypatch.setattr("django.core.mail.EmailMessage.send", fail)


# --- Queueing (outbox) -----------------------------------------------------------------------------------


def test_queue_email_refuses_to_run_outside_a_transaction(student, monkeypatch):
    # Every test already runs inside a transaction, so "outside" is simulated at the one point checked.
    monkeypatch.setattr(service, "connection", SimpleNamespace(in_atomic_block=False))
    with pytest.raises(NotInTransaction):
        queue_email(Template.PASSWORD_CHANGED, account=student, trigger="t", correlation_id=CID)


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_an_email_is_recorded_exactly_when_its_transaction_commits(
    student, django_capture_on_commit_callbacks
):
    with pytest.raises(RuntimeError), transaction.atomic():
        queue_email(Template.PASSWORD_CHANGED, account=student, trigger="t", correlation_id=CID)
        raise RuntimeError("the business change fails")
    assert not EmailLog.objects.exists() and mail.outbox == []

    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        _queue(student)
    assert len(callbacks) == 1
    row = EmailLog.objects.get()
    assert (row.recipient, row.template, row.trigger, row.correlation_id) == (
        "student@example.com",
        "password_changed",
        "test.trigger",
        CID,
    )
    assert row.created_at is not None and row.state == EmailState.SENT and row.sent_at is not None
    assert row.attempts == 1 and len(mail.outbox) == 1


@pytest.mark.srs("FR-CNT-14", "FR-CNT-12", scope="infrastructure")
def test_the_log_records_the_fr_cnt_14_fields_and_never_a_body():
    columns = {field.name for field in EmailLog._meta.get_fields()}
    assert {"recipient", "template", "trigger", "created_at", "sent_at", "state", "last_error"} <= columns
    assert not columns & {"body", "subject", "content", "html", "text"}


def test_a_broker_failure_at_dispatch_leaves_the_email_pending_for_the_sweep(
    student, monkeypatch, django_capture_on_commit_callbacks
):
    def broker_down(*args, **kwargs):
        raise ConnectionError("broker unavailable")

    monkeypatch.setattr("apps.notifications.tasks.dispatch_email.delay", broker_down)
    with django_capture_on_commit_callbacks(execute=True):
        _queue(student)  # the business transaction is not disturbed
    row = EmailLog.objects.get()
    assert row.state == EmailState.PENDING and mail.outbox == []
    _due_a_second_ago(row)
    assert retry_pending_emails.apply().get() == 1
    row.refresh_from_db()
    assert row.state == EmailState.SENT and len(mail.outbox) == 1


def test_a_credential_template_needs_its_account(student):
    with pytest.raises(ValueError), transaction.atomic():
        queue_email(
            Template.SIGNUP_OTP, account=None, trigger="t", correlation_id=CID, recipient="x@example.com"
        )


def test_an_explicit_recipient_overrides_the_account_address(student):
    # The override is generic (OD-28: the email-change OTP goes to the new address). It is proven here with a
    # template whose currency does not depend on a pending change; PROFILE_OTP's own rule is in
    # test_stale_credential_emails.py.
    row = _queue(
        student, Template.SIGNUP_OTP, purpose=OtpPurpose.SIGNUP_VERIFICATION, recipient="new@example.com"
    )
    assert deliver(row.pk) == EmailState.SENT
    assert mail.outbox[0].to == ["new@example.com"]


@pytest.mark.srs("FR-DATA-25", "FR-CNT-14", scope="infrastructure")
def test_a_profile_otp_email_without_a_pending_change_is_not_current_and_mints_nothing(student):
    _activate(student)
    row = _queue(student, Template.PROFILE_OTP, purpose=OtpPurpose.EMAIL_CHANGE, recipient="new@example.com")
    assert deliver(row.pk) == EmailState.FAILED
    row.refresh_from_db()
    assert (row.state, row.last_error, row.attempts, row.sent_at) == (
        EmailState.FAILED,
        service.NOT_CURRENT,
        0,
        None,
    )
    assert mail.outbox == [] and not EmailOtp.objects.exists()


# --- Delivery, retries and failure --------------------------------------------------------------------------


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_a_failed_send_is_retried_with_backoff_and_finally_marked_failed(student, monkeypatch):
    _failing_send(monkeypatch)
    row = _queue(student)
    now = timezone.now() + timedelta(seconds=1)
    for attempt, wait in enumerate([1, 2, 4, 8], start=1):
        assert deliver(row.pk, now=now) == EmailState.PENDING
        row.refresh_from_db()
        assert row.attempts == attempt and row.next_attempt_at == now + timedelta(minutes=wait)
        assert deliver(row.pk, now=now) is None  # not due yet: nothing happens
        now = row.next_attempt_at
    assert deliver(row.pk, now=now) == EmailState.FAILED
    row.refresh_from_db()
    assert row.attempts == MAX_ATTEMPTS and row.sent_at is None
    assert deliver(row.pk, now=now + timedelta(days=1)) is None  # a failed email is final


def test_the_recorded_error_is_only_the_exception_type(student, monkeypatch):
    _failing_send(monkeypatch)
    row = _queue(student)
    deliver(row.pk)
    row.refresh_from_db()
    assert row.last_error == "SMTPException"  # no address, no code, no server text


def test_the_sweep_sends_only_due_pending_emails(student):
    due, later, sent = _queue(student), _queue(student), _queue(student)
    EmailLog.objects.filter(pk=later.pk).update(next_attempt_at=timezone.now() + timedelta(hours=1))
    EmailLog.objects.filter(pk=sent.pk).update(state=EmailState.SENT)
    _due_a_second_ago(due)
    assert retry_pending_emails.apply().get() == 1
    assert EmailLog.objects.get(pk=due.pk).state == EmailState.SENT
    assert EmailLog.objects.get(pk=later.pk).state == EmailState.PENDING


def test_password_changed_email_states_the_time(student):
    row = _queue(student)
    deliver(row.pk)
    when = timezone.localtime(row.created_at).strftime("%d %b %Y, %H:%M")
    assert when in mail.outbox[0].body  # FR-TEAM-15h: "including the time"


# --- Credentials are minted by the worker (TB-47) -----------------------------------------------------------


@pytest.mark.srs("FR-DATA-25", "FR-CNT-13", scope="infrastructure")
def test_an_otp_is_minted_at_send_time_and_only_its_hash_is_stored(student):
    row = _queue(student, Template.SIGNUP_OTP, purpose=OtpPurpose.SIGNUP_VERIFICATION)
    assert not EmailOtp.objects.exists()  # nothing minted while queued: the broker never sees a code
    deliver(row.pk)
    code = re.search(r"code is: (\d{6})", mail.outbox[0].body).group(1)
    otp = EmailOtp.objects.get()
    assert otp.purpose == OtpPurpose.SIGNUP_VERIFICATION and code not in otp.code_hash
    row.refresh_from_db()
    for value in [row.recipient, row.template, row.trigger, row.purpose, row.last_error]:
        assert code not in value


def test_a_credential_minted_for_an_email_that_failed_is_rolled_back(student, monkeypatch):
    _activate(student)  # a reset code is minted only for an account that may reset (F1)
    first = _queue(student, Template.RESET_OTP, purpose=OtpPurpose.PASSWORD_RESET)
    deliver(first.pk)
    live = EmailOtp.objects.get()
    _failing_send(monkeypatch)
    second = _queue(student, Template.RESET_OTP, purpose=OtpPurpose.PASSWORD_RESET)
    deliver(second.pk)
    assert list(EmailOtp.objects.all()) == [live]  # the unsent code never existed; the sent one still works


def test_a_setup_link_is_minted_at_send_time(student):
    staff = Account.objects.create_account(
        "staff@example.com", full_name="Staff", role=Role.VOLUNTEER, participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE, security_state=SecurityState.PENDING_PASSWORD_SETUP,
    )  # fmt: skip
    row = _queue(staff, Template.STAFF_SETUP_LINK)
    deliver(row.pk)
    assert f"{settings.SETUP_LINK_BASE_URL}?token=" in mail.outbox[0].body


# --- Two workers never send the same email (SKIP LOCKED) ----------------------------------------------------


def _params() -> dict:
    db = connection.settings_dict
    return {
        "host": db["HOST"],
        "port": db["PORT"],
        "dbname": db["NAME"],
        "user": db["USER"],
        "password": db["PASSWORD"],
    }  # noqa: E501


def test_a_row_claimed_by_another_worker_is_skipped_not_sent_twice():
    observer = connect_guarded(**_params(), autocommit=True)
    holder = connect_guarded(**_params())
    for conn in (observer, holder):
        conn.execute("SET lock_timeout = '10s'")
    holder.commit()
    email_id = observer.execute(
        "INSERT INTO notifications_emaillog (recipient, template, trigger, purpose, state, attempts,"
        " next_attempt_at, last_error, correlation_id, created_at)"
        " VALUES ('probe@example.com', 'password_changed', 'probe', '', 'PENDING', 0, now(), '', %s, now())"
        " RETURNING id",
        [uuid.uuid4()],
    ).fetchone()[0]
    try:
        holder.execute("SELECT id FROM notifications_emaillog WHERE id = %s FOR UPDATE", [email_id])
        assert deliver(email_id) is None  # another worker holds it: skipped, not waited for, not sent
        assert mail.outbox == []
    finally:
        holder.rollback()
        observer.execute("DELETE FROM notifications_emaillog WHERE id = %s", [email_id])
        holder.close()
        observer.close()


# --- Scheduling (TB-68) -------------------------------------------------------------------------------------


def test_the_retry_sweep_and_session_purge_are_scheduled():
    tasks = {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert tasks == {
        "notifications.retry_pending_emails",
        "accounts.purge_expired_sessions",
        "accounts.expire_unverified_signups",  # N-5 (17 December 2026)
        # Deliberate change (4.9b): the challenge trigger sweep and the challenge deadline sweep.
        "challenges.process_triggers",
        "challenges.sweep_deadlines",
        # Deliberate change (4.9c): the condition job and the orphan evidence cleanup.
        "challenges.process_conditions",
        "challenges.cleanup_orphan_evidence",
        "access.record_expired_grants",  # Task 11, C-7
        # Deliberate change (4.15a plan, "Review round 1" finding 1): the two retention jobs (NFR-PRIV-3,
        # SD-90, SD-92) join the beat schedule, so the pinned set grows from three tasks to five.
        "accounts.delete_due_pending_changes",
        "accounts.delete_due_id_documents",
        # Deliberate change (4.4a plan §12.2, LG-18): the redemption hold-expiry job (FR-LDG-19), 5 -> 6
        # tasks.
        "ledger.release_expired_holds",
        # Deliberate change (4.11b plan section 3, FR-TOP-18): the coin expiry sweep and its cohort runs.
        "ledger.run_coin_expiry",
        # Deliberate change (4.6a1 plan §14.3, CK-14): the unpaid-order expiry job (FR-REG-5c, 13), 6 -> 7.
        "registrations.expire_orders",
        # Deliberate change (4.6c1 TM-18): the held-confirmation re-evaluation job.
        "registrations.reevaluate_held",
        # Deliberate change (4.6d1 RL-4): the event-cancellation cascade, ending an Admin-cancelled event's
        # registrations and unpaid orders; never waits (SKIP LOCKED).
        "registrations.cancel_event_registrations",
        # Deliberate change (4.6d2 RL-11): the team roster lock sweep.
        "registrations.roster_lock",
        # Deliberate change (4.5 plan section 12.2, PY-11, review M-4): the payment expiry job (FR-PAY-11) and
        # the reprocessing job for receipts left RECEIVED, 6 -> 8 tasks.
        "payments.expire_due",
        "payments.reprocess_received",
        # Deliberate change (4.10 plan PR-20): the market close job (FR-PRD-5) and the resolution applier
        # (FR-PRD-15), 6 -> 8 tasks.
        "predictions.close_due_markets",
        "predictions.apply_resolutions",
        # Deliberate change (4.13a plan section 13.3, section 5.5, ED-33): the accommodation hold sweep and
        # the
        # welfare purge.
        "accommodation.expire_holds",
        "accommodation.purge_welfare",
        # Deliberate change (4.11a plan section 13.3, TU-16): the top-up expiry job (FR-PAY-11).
        "topups.expire_due",
        # Deliberate change (4.7b1 plan 13.4, AN-9): the announcement email fan-out job (FR-CNT-8, FR-CNT-11).
        "content.announcements_fan_out",
        # Deliberate change (4.14b1 plan RC-2): fail a gateway reconciliation run that stopped.
        "reconciliation.fail_stale_runs",
        # Deliberate change (4.15b PG-9): delete personal-data exports 30 days old.
        "privacy.delete_expired_exports",
        "privacy.begin_due_purges",
        "privacy.resume_stalled_purges",
        # Deliberate change (4.8c plan C.10): clean up unattached orphan evidence files.
        "sidequest.cleanup_orphan_evidence",
        # Deliberate change (4.8d plan LB-07): settle due SideQuest festival days automatically.
        "sidequest.settle_due_days",
    }
    compose = (Path(settings.BASE_DIR).parent / "docker-compose.yml").read_text(encoding="utf-8")
    assert "\n  beat:\n" in compose and '"celery", "-A", "config", "beat"' in compose


def test_only_email_is_configured_as_an_outbound_channel():
    # FR-CNT-12: no SMS, push or messaging integration exists among the installed apps.
    assert not [
        app for app in settings.INSTALLED_APPS if re.search(r"sms|push|whatsapp|twilio|fcm", app, re.I)
    ]
