# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""Profile changes under concurrency, on two connections (Phase 2 Task 12; SD-87, SD-81).

Real services on real worker connections, both committing. Audit queries are scoped by `target_type` and
`target_id`. Run as its own session: `pytest tests_committed`.

- Two accounts confirm the same new email at once: the unique index decides, one wins, the other gets
  `VALIDATION_FAILED` on `email` through the savepoint, and its pending change is retired cleanly.
- A profile request supersedes an earlier one while the email worker is trying to send the earlier email:
  the worker finds the account locked and leaves the email for the sweep; once the request commits, the
  earlier email is refused as not current and only the newer one mints a code.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts import credentials
from apps.accounts.identifiers import new_unique_user_id
from apps.accounts.models import (
    Account,
    AccountState,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PendingProfileChange,
    ProfileField,
    Role,
)
from apps.accounts.serializers import EMAIL_TAKEN
from apps.accounts.services import profile
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications import service
from apps.notifications.models import EmailLog, EmailState
from tests_committed.race import audit_actions, committed, pause_race

pytestmark = pytest.mark.django_db
PASSWORD = "correct horse battery staple"


def _participant() -> int:
    def make():
        account = Account.objects.create_account(
            f"race-{uuid.uuid4().hex[:10]}@example.com",
            password=PASSWORD,
            full_name="Race Student",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.NMIMS,
            state=AccountState.ACTIVE,
            unique_user_id=new_unique_user_id(),
            sap_id=f"7{secrets.randbelow(10**9):09d}",
        )
        return account.pk

    return committed(make)


def _pending_email(pk: int, value: str) -> str:
    """A committed pending email change with a live code minted after it; the code."""

    def make():
        PendingProfileChange.objects.create(account_id=pk, field=ProfileField.EMAIL, new_value=value)
        PendingProfileChange.objects.filter(account_id=pk).update(
            created_at=timezone.now() - timedelta(minutes=1)
        )
        return credentials.issue_otp(Account.objects.get(pk=pk), OtpPurpose.EMAIL_CHANGE)[0]

    return committed(make)


def _confirm(pk: int, code: str):
    return lambda: (
        profile.confirm_change(
            Account.objects.get(pk=pk), OtpPurpose.EMAIL_CHANGE, code, source_address=None
        ).email
    )


def _live_pending(pk: int) -> int:
    return PendingProfileChange.objects.filter(account_id=pk, consumed_at__isnull=True).count()


def test_two_accounts_confirming_the_same_email_at_once_one_wins_and_the_other_is_refused_cleanly(
    monkeypatch, observer
):
    one, two = _participant(), _participant()
    wanted = f"contested-{uuid.uuid4().hex[:8]}@example.com"
    code_one, code_two = _pending_email(one, wanted), _pending_email(two, wanted)
    before_two = Account.objects.get(pk=two).email
    results = pause_race(
        monkeypatch,
        observer,
        _confirm(one, code_one),
        _confirm(two, code_two),
        owner=profile,
        name="_retire_what_names_the_old_address",  # `first` has applied its email, uncommitted
    )
    assert results["first"] == ("ok", wanted)
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")  # the unique index decided
    assert results["second_errors"] == {"email": EMAIL_TAKEN}
    assert Account.objects.get(pk=one).email == wanted
    assert Account.objects.get(pk=two).email == before_two  # nothing half-applied
    assert Account.objects.filter(email__iexact=wanted).count() == 1
    assert _live_pending(one) == 0 and _live_pending(two) == 0  # one confirmed, the other retired
    assert not EmailOtp.objects.filter(account_id=two, consumed_at__isnull=True).exists()
    assert audit_actions(one) == [AuditAction.OTP_VERIFIED, AuditAction.PROFILE_CHANGED]
    assert audit_actions(two) == [AuditAction.OTP_VERIFIED]  # the code was spent; nothing was changed
    verified = AuditLog.objects.get(
        target_type="account", target_id=str(two), action=AuditAction.OTP_VERIFIED
    )
    assert verified.metadata["outcome"] == "value_taken"


def _sent_by_worker(row_pk: int):
    return lambda: service.deliver(row_pk, now=timezone.now() + timedelta(seconds=1))


def test_a_request_that_supersedes_an_earlier_one_while_the_worker_is_sending_it_leaves_one_live_code(
    monkeypatch, observer
):
    monkeypatch.setattr(
        service, "_dispatch", lambda email_id: None
    )  # rows stay PENDING for the test's worker
    pk = _participant()
    first_value, second_value = "first-value@example.com", "second-value@example.com"

    def request(value: str):
        return lambda: (
            profile.update_profile(
                Account.objects.get(pk=pk), {"current": PASSWORD, "email": value}, source_address=None
            ).pk
        )

    committed(request(first_value))
    (earlier,) = EmailLog.objects.filter(account_id=pk, template="profile_otp")
    results = pause_race(
        monkeypatch,
        observer,
        request(second_value),
        _sent_by_worker(earlier.pk),
        owner=profile,
        name="_request_change",  # `first` holds the account row with the newer request uncommitted
        second_blocks=False,
    )
    assert results["first"] == ("ok", pk)
    assert results["second"] == ("ok", None)  # the worker found the account locked and did nothing
    earlier.refresh_from_db()
    assert earlier.state == EmailState.PENDING and earlier.attempts == 0
    assert not EmailOtp.objects.filter(account_id=pk).exists()  # nothing minted for the superseded request

    later = EmailLog.objects.filter(account_id=pk, template="profile_otp").exclude(pk=earlier.pk).get()
    assert committed(_sent_by_worker(earlier.pk)) == EmailState.FAILED  # the sweep reaches it: not current
    earlier.refresh_from_db()
    assert earlier.last_error == service.NOT_CURRENT and not EmailOtp.objects.filter(account_id=pk).exists()
    assert committed(_sent_by_worker(later.pk)) == EmailState.SENT
    (live,) = PendingProfileChange.objects.filter(account_id=pk, consumed_at__isnull=True)
    assert live.new_value == second_value and later.recipient == second_value
    assert EmailOtp.objects.filter(account_id=pk, purpose=OtpPurpose.EMAIL_CHANGE).count() == 1
