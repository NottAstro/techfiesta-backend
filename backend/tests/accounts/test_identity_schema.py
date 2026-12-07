"""Identity schema rules enforced by PostgreSQL (Phase 2 Task 2; SD-16, SD-17, SD-19).

Every refusal is checked by SQLSTATE, so a test cannot pass for the wrong reason.
"""

from __future__ import annotations

import itertools
from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    CredentialKind,
    CredentialSetupToken,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PasswordResetToken,
    PendingProfileChange,
    ProfileField,
    Role,
    SessionKind,
)
from apps.festival.models import Campus

pytestmark = pytest.mark.django_db

CHECK_VIOLATION = "23514"
UNIQUE_VIOLATION = "23505"
NOT_NULL_VIOLATION = "23502"
FOREIGN_KEY_VIOLATION = "23503"

_numbers = itertools.count(1)


def _hash() -> str:
    return f"{next(_numbers):064x}"


def _account(email: str | None = None, **fields) -> Account:
    values = {
        "full_name": "Test Person",
        "role": Role.PARTICIPANT,
        "participant_type": ParticipantType.NMIMS,
        "state": AccountState.PENDING_OTP,
    }
    values.update(fields)
    return Account.objects.create_account(email or f"person{next(_numbers)}@example.com", **values)


def _sqlstate(write) -> str | None:
    """Run `write` in a savepoint; return the SQLSTATE PostgreSQL refused it with, or None if it succeeded."""
    try:
        with transaction.atomic():
            write()
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # surface deferred FK checks now
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None)
    return None


def _later(minutes: int = 10):
    return timezone.now() + timedelta(minutes=minutes)


# --- Account (FR-TEAM-16, FR-TEAM-17, TB-53; SD-17) --------------------------------------------------------


@pytest.mark.srs("FR-TEAM-16", scope="infrastructure")
def test_only_nmims_accounts_may_hold_a_sap_id():
    assert _account(sap_id="70123456").sap_id == "70123456"
    assert _sqlstate(lambda: _account(participant_type=ParticipantType.EXTERNAL, sap_id="70123457")) == (
        CHECK_VIOLATION
    )
    assert _sqlstate(
        lambda: _account(role=Role.ADMIN, participant_type=ParticipantType.STAFF, sap_id="70123458")
    ) == (CHECK_VIOLATION)


@pytest.mark.srs("FR-TEAM-17", scope="infrastructure")
@pytest.mark.parametrize("state", [AccountState.ACTIVE, AccountState.SUSPENDED])
def test_an_active_or_suspended_participant_must_have_a_unique_user_id(state):
    assert _sqlstate(lambda: _account(state=state)) == CHECK_VIOLATION
    assert _account(state=state, unique_user_id=f"TF26-{next(_numbers):08d}").state == state


def test_participants_awaiting_activation_and_staff_need_no_unique_user_id():
    for state in (AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL, AccountState.REJECTED):
        assert _account(state=state, participant_type=ParticipantType.EXTERNAL).unique_user_id is None
    staff = _account(role=Role.VOLUNTEER, participant_type=ParticipantType.STAFF, state=AccountState.ACTIVE)
    assert staff.unique_user_id is None


@pytest.mark.parametrize(
    ("role", "participant_type"),
    [
        (Role.PARTICIPANT, ParticipantType.STAFF),
        (Role.ADMIN, ParticipantType.NMIMS),
        (Role.VENDOR, ParticipantType.EXTERNAL),
    ],
)
def test_role_and_participant_type_must_agree(role, participant_type):
    assert _sqlstate(lambda: _account(role=role, participant_type=participant_type)) == CHECK_VIOLATION


@pytest.mark.srs("FR-TEAM-3", "FR-CFG-12", scope="infrastructure")
def test_only_nmims_accounts_may_have_a_campus():
    campus = Campus.objects.create(name="Test Campus A")
    assert _account(campus=campus).campus == campus
    assert _sqlstate(lambda: _account(participant_type=ParticipantType.EXTERNAL, campus=campus)) == (
        CHECK_VIOLATION
    )


@pytest.mark.srs("FR-TEAM-19", scope="infrastructure")
@pytest.mark.parametrize(
    "bad",
    [
        "TEST-0001",
        "TF26-1234567",
        "TF26-123456789",
        "tf26-ABCDEFGH",
        "TF26-ABCDEFGI",
        "TF26-ABCDEFGL",
        "TF26-ABCDEFGO",
        "TF26-ABCDEFGU",
        "TF27-ABCDEFGH",
    ],
)
def test_unique_user_id_must_match_the_approved_format(bad):
    assert _sqlstate(lambda: _account(unique_user_id=bad)) == CHECK_VIOLATION


def test_a_well_formed_unique_user_id_is_accepted():
    assert _account(unique_user_id="TF26-0123ABZY").unique_user_id == "TF26-0123ABZY"


# --- Sessions (NFR-SEC-2, NFR-SEC-2a, NFR-SEC-3; SD-16) ----------------------------------------------------


def _session(account: Account | None, kind: str = SessionKind.PARTICIPANT, key: str | None = None):
    return AccountSession.objects.create(
        session_key=key or f"s{next(_numbers):039d}",
        session_data="",
        expire_date=_later(60),
        account=account,
        kind=kind,
    )


@pytest.mark.srs("NFR-SEC-2", "NFR-SEC-2a", scope="infrastructure")
def test_every_persisted_session_belongs_to_an_account():
    assert _sqlstate(lambda: _session(None)) == NOT_NULL_VIOLATION
    session = _session(_account())
    assert session.account_id is not None


@pytest.mark.srs("NFR-SEC-3", scope="infrastructure")
def test_a_session_kind_is_staff_or_participant():
    account = _account()
    assert _sqlstate(lambda: _session(account, kind="KIOSK")) == CHECK_VIOLATION
    assert _session(account, kind=SessionKind.STAFF).kind == SessionKind.STAFF


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_all_sessions_of_an_account_are_reachable_through_one_key():
    account, other = _account(), _account()
    for _ in range(3):
        _session(account)
    _session(other)
    assert AccountSession.objects.filter(account=account).count() == 3
    AccountSession.objects.filter(account=account).delete()  # the Task 3/6 invalidation is this one statement
    assert AccountSession.objects.filter(account=other).count() == 1


def test_deleting_an_account_removes_its_sessions_and_credentials_through_the_orm():
    account = _account()
    _session(account)
    EmailOtp.objects.create(
        account=account, purpose=OtpPurpose.SIGNUP_VERIFICATION, code_hash=_hash(), expires_at=_later()
    )
    account.delete()
    assert not AccountSession.objects.exists()
    assert not EmailOtp.objects.exists()


def test_the_database_refuses_a_raw_delete_of_an_account_that_still_has_sessions():
    account = _account()
    _session(account)

    def delete_raw():
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM accounts_account WHERE id = %s", [account.pk])

    assert _sqlstate(delete_raw) == FOREIGN_KEY_VIOLATION


# --- Email OTPs (FR-DATA-25, FR-DATA-26, FR-TEAM-15j) ----------------------------------------------------


def _otp(account: Account, purpose: str = OtpPurpose.SIGNUP_VERIFICATION, **fields) -> EmailOtp:
    values = {"code_hash": _hash(), "expires_at": _later()}
    values.update(fields)
    return EmailOtp.objects.create(account=account, purpose=purpose, **values)


@pytest.mark.srs("FR-DATA-26")
def test_at_most_one_live_otp_per_account_and_purpose():
    account = _account()
    first = _otp(account)
    assert _sqlstate(lambda: _otp(account)) == UNIQUE_VIOLATION
    _otp(account, purpose=OtpPurpose.PASSWORD_RESET)  # a different purpose is independent
    EmailOtp.objects.filter(pk=first.pk).update(consumed_at=timezone.now())
    _otp(account)  # once consumed, a new live OTP is allowed
    live = EmailOtp.objects.filter(account=account, purpose=OtpPurpose.SIGNUP_VERIFICATION, consumed_at=None)
    assert live.count() == 1


@pytest.mark.srs("FR-TEAM-15j", scope="infrastructure")
def test_an_otp_purpose_must_be_one_of_the_four_purposes():
    account = _account()
    assert _sqlstate(lambda: _otp(account, purpose="LOGIN")) == CHECK_VIOLATION
    for purpose in OtpPurpose.values:
        _otp(_account(), purpose=purpose)


@pytest.mark.srs("FR-DATA-25", "AT-ACC-35", scope="infrastructure")
@pytest.mark.parametrize("bad", ["482913", "A" * 64, "g" * 64, "a" * 63, "a" * 65])
def test_an_otp_is_stored_only_as_a_64_character_lowercase_hex_hash(bad):
    assert _sqlstate(lambda: _otp(_account(), code_hash=bad)) in (CHECK_VIOLATION, "22001")  # 22001: too long


def test_an_otp_attempt_count_cannot_be_negative():
    assert _sqlstate(lambda: _otp(_account(), attempt_count=-1)) == CHECK_VIOLATION


# --- Credential setup tokens (FR-DATA-29, FR-DATA-30, FR-RBAC-14b/14c/14f/14g) -----------------------------


def _setup_token(account: Account, **fields) -> CredentialSetupToken:
    values = {"kind": CredentialKind.SETUP_LINK, "token_hash": _hash(), "expires_at": _later(24 * 60)}
    values.update(fields)
    return CredentialSetupToken.objects.create(account=account, **values)


def _staff() -> Account:
    return _account(role=Role.VOLUNTEER, participant_type=ParticipantType.STAFF, state=AccountState.ACTIVE)


@pytest.mark.srs("FR-DATA-30", "FR-RBAC-14c", scope="infrastructure")
def test_at_most_one_live_setup_credential_per_account():
    staff = _staff()
    first = _setup_token(staff)
    assert _sqlstate(lambda: _setup_token(staff, kind=CredentialKind.TEMPORARY_PASSWORD)) == UNIQUE_VIOLATION
    CredentialSetupToken.objects.filter(pk=first.pk).update(superseded_at=timezone.now())
    second = _setup_token(staff)  # a reissue supersedes, then inserts
    CredentialSetupToken.objects.filter(pk=second.pk).update(consumed_at=timezone.now())
    _setup_token(staff)


@pytest.mark.srs("FR-RBAC-14f", scope="infrastructure")
def test_a_credential_hash_can_never_repeat_across_accounts_or_reissues():
    shared = _hash()
    _setup_token(_staff(), kind=CredentialKind.TEMPORARY_PASSWORD, token_hash=shared)
    assert _sqlstate(
        lambda: _setup_token(_staff(), kind=CredentialKind.TEMPORARY_PASSWORD, token_hash=shared)
    ) == (UNIQUE_VIOLATION)


def test_a_setup_credential_cannot_be_both_consumed_and_superseded():
    now = timezone.now()
    assert _sqlstate(lambda: _setup_token(_staff(), consumed_at=now, superseded_at=now)) == CHECK_VIOLATION


@pytest.mark.srs("FR-DATA-29", "AT-ACC-56", scope="infrastructure")
def test_a_setup_credential_is_stored_only_as_a_hash_and_its_kind_is_checked():
    assert _sqlstate(lambda: _setup_token(_staff(), token_hash="TemporaryPassword1")) in (CHECK_VIOLATION,)
    assert _sqlstate(lambda: _setup_token(_staff(), kind="MAGIC_LINK")) == CHECK_VIOLATION


def test_the_admin_who_issued_a_credential_cannot_be_deleted():
    admin = _account(role=Role.ADMIN, participant_type=ParticipantType.STAFF, state=AccountState.ACTIVE)
    _setup_token(_staff(), issued_by=admin)
    with pytest.raises(ProtectedError):
        admin.delete()


# --- Password reset tokens (FR-DATA-27; SD-19) -----------------------------------------------------------


def _reset_token(account: Account, **fields) -> PasswordResetToken:
    values = {"token_hash": _hash(), "expires_at": _later()}
    values.update(fields)
    return PasswordResetToken.objects.create(account=account, **values)


@pytest.mark.srs("FR-DATA-27", scope="infrastructure")
def test_at_most_one_live_reset_token_per_account_and_each_hash_is_unique():
    account = _account()
    first = _reset_token(account)
    assert _sqlstate(lambda: _reset_token(account)) == UNIQUE_VIOLATION
    PasswordResetToken.objects.filter(pk=first.pk).update(consumed_at=timezone.now())
    _reset_token(account)
    assert _sqlstate(lambda: _reset_token(_account(), token_hash=first.token_hash)) == UNIQUE_VIOLATION
    assert _sqlstate(lambda: _reset_token(_account(), token_hash="reset-token")) == CHECK_VIOLATION


def test_a_reset_token_has_no_database_link_to_an_otp():
    # SD-19: completion consumes the account's single live reset OTP; the schema carries no relationship.
    columns = {field.column for field in PasswordResetToken._meta.concrete_fields}
    assert columns == {"id", "account_id", "token_hash", "expires_at", "consumed_at", "created_at"}


# --- Pending profile changes (FR-TEAM-50; OD-28) -----------------------------------------------------------


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_at_most_one_pending_change_per_account_and_field():
    account = _account()
    first = PendingProfileChange.objects.create(
        account=account, field=ProfileField.EMAIL, new_value="n@example.com"
    )
    assert (
        _sqlstate(
            lambda: PendingProfileChange.objects.create(
                account=account, field=ProfileField.EMAIL, new_value="m@x.com"
            )
        )
        == UNIQUE_VIOLATION
    )
    PendingProfileChange.objects.create(account=account, field=ProfileField.SAP, new_value="70123459")
    PendingProfileChange.objects.filter(pk=first.pk).update(consumed_at=timezone.now())
    PendingProfileChange.objects.create(account=account, field=ProfileField.EMAIL, new_value="m@example.com")


def test_a_pending_change_needs_a_known_field_and_a_value():
    account = _account()
    assert (
        _sqlstate(lambda: PendingProfileChange.objects.create(account=account, field="NAME", new_value="x"))
        == CHECK_VIOLATION
    )
    assert (
        _sqlstate(
            lambda: PendingProfileChange.objects.create(account=account, field=ProfileField.SAP, new_value="")
        )
        == CHECK_VIOLATION
    )


# --- No plaintext credential anywhere in the identity schema (FR-DATA-25, FR-DATA-29) ----------------------

IDENTITY_TABLES = (
    "accounts_accountsession",
    "accounts_emailotp",
    "accounts_credentialsetuptoken",
    "accounts_passwordresettoken",
    "accounts_pendingprofilechange",
    "access_permissiongrant",
    "notifications_emaillog",
    "festival_platformsettings",
    "festival_platformsettingshistory",
    "festival_campus",
)
CREDENTIAL_WORDS = ("password", "otp", "token", "code", "secret", "pin")


@pytest.mark.srs("FR-DATA-25", "FR-DATA-29", "AT-ACC-35", "AT-ACC-56", scope="infrastructure")
def test_credential_columns_hold_hashes_only():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name, data_type, character_maximum_length"
            " FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ANY(%s)",
            [list(IDENTITY_TABLES)],
        )
        columns = cursor.fetchall()
    assert {table for table, *_ in columns} == set(IDENTITY_TABLES)
    # Only a text column can hold a credential; integer settings such as otp_validity_minutes cannot.
    credential_like = {
        (table, column, data_type, length)
        for table, column, data_type, length in columns
        if data_type in ("character varying", "character", "text", "jsonb")
        and any(word in column for word in CREDENTIAL_WORDS)
    }
    assert credential_like == {
        ("accounts_emailotp", "code_hash", "character varying", 64),
        ("accounts_credentialsetuptoken", "token_hash", "character varying", 64),
        ("accounts_passwordresettoken", "token_hash", "character varying", 64),
    }
