"""Credentials: OTPs, setup links, reset tokens, temporary passwords (Phase 2 Task 6).

FR-DATA-25–30, NFR-SEC-9, FR-TEAM-15j/15k, FR-RBAC-14b/14c/14e/14f/14g, AT-ACC-35, AT-ACC-56; TB-47, TB-54.
The endpoints that use these services arrive in Tasks 7 and 9, so most markers are infrastructure scope.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import Throttled

from apps.accounts import credentials, passwords
from apps.accounts.credentials import CredentialError
from apps.accounts.models import (
    Account,
    AccountState,
    CredentialKind,
    CredentialSetupToken,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PasswordResetToken,
    Role,
)
from apps.notifications.service import deliver, queue_email
from apps.notifications.templates import Template

pytestmark = pytest.mark.django_db
CID = uuid.UUID(int=11)
SIGNUP, RESET = OtpPurpose.SIGNUP_VERIFICATION, OtpPurpose.PASSWORD_RESET


def _account(email="person@example.com", role=Role.PARTICIPANT, **extra) -> Account:
    staff = role != Role.PARTICIPANT
    fields = {
        "full_name": "Priya Raman",
        "role": role,
        "participant_type": ParticipantType.STAFF if staff else ParticipantType.EXTERNAL,
        "state": AccountState.ACTIVE if staff else AccountState.PENDING_OTP,
        **extra,
    }
    return Account.objects.create_account(email, password="correct horse battery staple", **fields)


def _code(error) -> str:
    return error.value.code


def _all_text_of(row) -> str:
    """Every text column a plaintext credential could have been written to. Hash columns are excluded (each
    test proves the hash is the HMAC of the value), as are ids and timestamps: a random six-digit OTP can
    occur by chance in a microsecond timestamp or a hex digest, which made this check flaky."""
    hashes = {"code_hash", "token_hash"}
    return " ".join(
        str(getattr(row, f.attname))
        for f in row._meta.concrete_fields
        if f.get_internal_type() in {"CharField", "TextField", "JSONField"} and f.attname not in hashes
    )


# --- Storage: hashes only (FR-DATA-25, FR-DATA-29) ---------------------------------------------------------


@pytest.mark.srs("FR-DATA-25", "AT-ACC-35", "FR-TEAM-15j")
def test_AT_ACC_35_an_otp_row_holds_a_hash_and_a_purpose_and_the_code_is_nowhere():
    account = _account()
    with transaction.atomic():
        row = queue_email(
            Template.SIGNUP_OTP, account=account, trigger="signup", correlation_id=CID, purpose=SIGNUP
        )
    assert (
        deliver(row.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    )  # minted by the worker (TB-47), as in production
    code = re.search(r"code is: (\d{6})", mail.outbox[0].body).group(1)
    otp = EmailOtp.objects.get()
    assert otp.purpose == SIGNUP and re.fullmatch(r"[0-9a-f]{64}", otp.code_hash)
    assert code not in _all_text_of(otp)
    assert otp.code_hash == credentials.otp_hash(account.pk, SIGNUP, code)


@pytest.mark.srs("FR-DATA-29", "AT-ACC-56")
def test_AT_ACC_56_setup_token_and_temporary_password_rows_hold_only_hashes():
    staff, admin = _account("staff@example.com", Role.VOLUNTEER), _account("admin@example.com", Role.ADMIN)
    token, _ = credentials.issue_setup_token(staff, issued_by=admin)
    other = _account("staff2@example.com", Role.COIN_MANAGER)
    password, record = passwords.issue_temporary_password(other, issued_by=admin, correlation_id=CID)
    setup = CredentialSetupToken.objects.get(kind=CredentialKind.SETUP_LINK)
    for row, value, namespace in [(setup, token, "setup"), (record, password, "temporary")]:
        assert re.fullmatch(r"[0-9a-f]{64}", row.token_hash)
        assert row.token_hash == credentials.token_hash(namespace, value)
        assert value not in _all_text_of(row)
    other.refresh_from_db()
    assert password not in other.password  # the account holds only the password hasher's output


def test_hashes_bind_the_account_and_the_purpose():
    assert credentials.otp_hash(1, SIGNUP, "123456") != credentials.otp_hash(2, SIGNUP, "123456")
    assert credentials.otp_hash(1, SIGNUP, "123456") != credentials.otp_hash(1, RESET, "123456")
    assert credentials.token_hash("setup", "t") != credentials.token_hash("reset", "t")


def test_without_the_hmac_key_no_credential_can_be_issued_or_checked():
    account = _account()
    with override_settings(CREDENTIAL_HMAC_KEY=""), pytest.raises(ImproperlyConfigured):
        credentials.issue_otp(account, SIGNUP)
    with override_settings(CREDENTIAL_HMAC_KEY=""), pytest.raises(ImproperlyConfigured):
        credentials.find_setup_token("anything")


# --- OTPs (NFR-SEC-9, FR-DATA-26) -------------------------------------------------------------------------


def test_an_otp_is_six_digits_from_the_secrets_module(monkeypatch):
    calls = []
    monkeypatch.setattr(credentials.secrets, "randbelow", lambda n: calls.append(n) or 42)
    code, minutes = credentials.issue_otp(_account(), SIGNUP)
    assert (code, minutes, calls) == ("000042", 10, [1_000_000])  # SRS §4.5: 10 minutes


@pytest.mark.srs("FR-DATA-26", scope="infrastructure")
def test_a_new_otp_supersedes_the_live_one(monkeypatch):
    draws = iter([111111, 222222])
    monkeypatch.setattr(credentials.secrets, "randbelow", lambda n: next(draws))
    account = _account()
    first, _ = credentials.issue_otp(account, SIGNUP)
    second, _ = credentials.issue_otp(account, SIGNUP)
    assert EmailOtp.objects.filter(account=account, purpose=SIGNUP, consumed_at__isnull=True).count() == 1
    with pytest.raises(CredentialError) as refused:
        credentials.verify_otp(account, SIGNUP, first)
    assert _code(refused) == "OTP_INVALID"
    assert credentials.verify_otp(account, SIGNUP, second).consumed_at is not None


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_an_otp_is_single_use():
    account = _account()
    code, _ = credentials.issue_otp(account, SIGNUP)
    credentials.verify_otp(account, SIGNUP, code)
    with pytest.raises(CredentialError) as refused:
        credentials.verify_otp(account, SIGNUP, code)
    assert _code(refused) == "OTP_INVALID"


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_an_otp_expires_after_the_configured_window():
    account = _account()
    code, minutes = credentials.issue_otp(account, SIGNUP)
    late = timezone.now() + timedelta(minutes=minutes, seconds=1)
    with pytest.raises(CredentialError) as refused:
        credentials.verify_otp(account, SIGNUP, code, now=late)
    assert _code(refused) == "OTP_EXPIRED"
    assert EmailOtp.objects.get().consumed_at is None


def test_a_wrong_code_is_counted_on_the_row_and_refused():
    account = _account()
    code, _ = credentials.issue_otp(account, SIGNUP)
    wrong = "000000" if code != "000000" else "111111"
    with pytest.raises(CredentialError) as refused:
        credentials.verify_otp(account, SIGNUP, wrong)
    assert _code(refused) == "OTP_INVALID" and refused.value.errors == {"otp": "The code is incorrect."}
    assert EmailOtp.objects.get().attempt_count == 1


@pytest.mark.srs("FR-TEAM-15j", scope="infrastructure")
@pytest.mark.parametrize(("issued", "offered"), [(SIGNUP, RESET), (RESET, SIGNUP)])
def test_an_otp_of_another_purpose_is_refused_as_a_purpose_mismatch(issued, offered):
    account = _account()
    code, _ = credentials.issue_otp(account, issued)
    with pytest.raises(CredentialError) as refused:
        credentials.verify_otp(account, offered, code)
    assert _code(refused) == "OTP_PURPOSE_MISMATCH"
    # B-01: never accepted for the wrong purpose, and burned so the guess cannot be re-tested elsewhere.
    assert EmailOtp.objects.get().consumed_at is not None


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k", scope="infrastructure")
def test_repeated_failures_lock_verification_even_for_the_right_code_and_a_resend_does_not_unlock():
    account = _account()
    code, _ = credentials.issue_otp(account, RESET)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):  # TB-54: 5 failures
        with pytest.raises(CredentialError):
            credentials.verify_otp(account, RESET, wrong)
    with pytest.raises(Throttled):
        credentials.verify_otp(account, RESET, code)
    fresh, _ = credentials.issue_otp(account, RESET)  # a resend
    with pytest.raises(Throttled):
        credentials.verify_otp(account, RESET, fresh)


def test_verification_without_consumption_leaves_the_otp_live():
    account = _account()
    code, _ = credentials.issue_otp(account, RESET)
    credentials.verify_otp(account, RESET, code, consume=False)
    assert credentials.verify_otp(account, RESET, code).consumed_at is not None


# --- Setup links (FR-RBAC-14b, 14c; FR-DATA-30) -------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14b", "FR-DATA-30", scope="infrastructure")
def test_a_setup_token_is_found_until_it_expires():
    staff = _account("staff@example.com", Role.VOLUNTEER)
    token, hours = credentials.issue_setup_token(staff)
    assert hours == 24 and credentials.find_setup_token(token).account_id == staff.pk
    later = timezone.now() + timedelta(hours=24, seconds=1)
    with pytest.raises(CredentialError) as refused:
        credentials.find_setup_token(token, now=later)
    assert _code(refused) == "SETUP_TOKEN_EXPIRED"


@pytest.mark.srs("FR-RBAC-14c", "FR-DATA-30", scope="infrastructure")
def test_reissuing_a_setup_link_invalidates_the_previous_one():
    staff = _account("staff@example.com", Role.VOLUNTEER)
    first, _ = credentials.issue_setup_token(staff)
    second, _ = credentials.issue_setup_token(staff)
    with pytest.raises(CredentialError) as refused:
        credentials.find_setup_token(first)
    assert _code(refused) == "SETUP_TOKEN_INVALID"
    assert credentials.find_setup_token(second)
    assert (
        CredentialSetupToken.objects.filter(consumed_at__isnull=True, superseded_at__isnull=True).count() == 1
    )


def test_an_unknown_setup_token_is_invalid():
    with pytest.raises(CredentialError) as refused:
        credentials.find_setup_token("not-a-token")
    assert _code(refused) == "SETUP_TOKEN_INVALID"


# --- Temporary passwords (FR-RBAC-14e–14i) ------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14e", "AT-ACC-42", scope="infrastructure")
def test_a_temporary_password_comes_from_the_secrets_module(monkeypatch):
    drawn = []

    def choice(alphabet):
        drawn.append(alphabet)
        return alphabet[len(drawn) % len(alphabet)]

    monkeypatch.setattr(credentials.secrets, "choice", choice)
    value = credentials.new_temporary_password()
    assert len(value) == 16 and drawn == [credentials.TEMPORARY_PASSWORD_ALPHABET] * 16
    assert not set(value) & set("IOlo01")


@pytest.mark.srs("FR-RBAC-14f", "AT-ACC-43", scope="infrastructure")
def test_four_temporary_passwords_all_differ_and_none_derives_from_the_account():
    admin = _account("admin@example.com", Role.ADMIN)
    first = _account("first.staff@example.com", Role.VOLUNTEER, full_name="First Staff")
    second = _account("second.staff@example.com", Role.VOLUNTEER, full_name="Second Staff")
    values = [
        passwords.issue_temporary_password(target, issued_by=admin, correlation_id=CID)[0]
        for target in (first, second, first, second)
    ]
    assert len(set(values)) == 4
    for value in values:
        for attribute in ["first", "second", "staff", "example", str(first.pk), str(second.pk)]:
            assert attribute.casefold() not in value.casefold()


def test_a_repeated_temporary_password_value_is_impossible(monkeypatch):
    admin, staff = _account("admin@example.com", Role.ADMIN), _account("staff@example.com", Role.VOLUNTEER)
    values = iter(["SameValueAbcdefg", "SameValueAbcdefg", "OtherValueHjkmnp"])
    monkeypatch.setattr(credentials, "new_temporary_password", lambda: next(values))
    assert (
        passwords.issue_temporary_password(staff, issued_by=admin, correlation_id=CID)[0]
        == "SameValueAbcdefg"
    )
    assert (
        passwords.issue_temporary_password(staff, issued_by=admin, correlation_id=CID)[0]
        == "OtherValueHjkmnp"
    )


@pytest.mark.srs("FR-RBAC-14g", scope="infrastructure")
def test_an_unused_temporary_password_expires_after_its_window():
    admin, staff = _account("admin@example.com", Role.ADMIN), _account("staff@example.com", Role.VOLUNTEER)
    passwords.issue_temporary_password(staff, issued_by=admin, correlation_id=CID)
    assert not credentials.temporary_password_expired(staff)
    assert credentials.temporary_password_expired(staff, now=timezone.now() + timedelta(hours=24, seconds=1))


def test_temporary_passwords_are_for_staff_only():
    admin = _account("admin@example.com", Role.ADMIN)
    with pytest.raises(ValueError):
        passwords.issue_temporary_password(_account(), issued_by=admin, correlation_id=CID)


# --- Reset tokens (FR-DATA-27) ------------------------------------------------------------------------------


@pytest.mark.srs("FR-DATA-27", scope="infrastructure")
def test_a_reset_token_is_replaced_by_a_new_one_and_expires():
    account = _account()
    first, _ = credentials.issue_reset_token(account)
    second, expires_at = credentials.issue_reset_token(account)
    assert PasswordResetToken.objects.count() == 1
    with pytest.raises(CredentialError) as refused:
        credentials.find_reset_token(first)
    assert _code(refused) == "RESET_TOKEN_INVALID"
    assert credentials.find_reset_token(second).account_id == account.pk
    with pytest.raises(CredentialError) as refused:
        credentials.find_reset_token(second, now=expires_at)
    assert _code(refused) == "RESET_TOKEN_EXPIRED"
