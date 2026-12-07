"""The Account model (SRS §16.2) and its database-level invariants."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.db import DataError, IntegrityError, connection, transaction
from django.test import override_settings

from apps.accounts.models import Account, AccountState, ParticipantType, Role, SecurityState, YearOfStudy
from config.settings import base

pytestmark = pytest.mark.django_db


def make(email="participant@example.com", password=None, **overrides) -> Account:
    fields = {
        "full_name": "Asha Patel",
        "role": Role.PARTICIPANT,
        "participant_type": ParticipantType.NMIMS,
        "state": AccountState.PENDING_OTP,
    }
    fields.update(overrides)
    return Account.objects.create_account(email, password=password, **fields)


def rejected(**update) -> bool:
    """True when the database refuses to store `update` on an existing account."""
    account = make(email=f"probe-{Account.objects.count()}@example.com")
    try:
        with transaction.atomic():
            Account.objects.filter(pk=account.pk).update(**update)
    except IntegrityError:
        return True
    return False


# --- NFR-SEC-1 / AT-ACC-14 -------------------------------------------------------------------------------


@pytest.mark.srs("NFR-SEC-1")
def test_AT_ACC_14_password_is_stored_with_argon2_never_plain_or_sha256():
    with override_settings(PASSWORD_HASHERS=base.PASSWORD_HASHERS):
        account = make(password="correct horse battery staple")
        account.refresh_from_db()
        assert account.password.startswith("argon2$argon2id$")
        assert "correct horse battery staple" not in account.password
        assert account.check_password("correct horse battery staple")
        assert not account.check_password("wrong")


def test_account_created_without_a_password_cannot_sign_in_with_any_password():
    account = make()
    assert not account.has_usable_password()


# --- FR-TEAM-7 / FR-TEAM-3 / AT-ACC-08: uniqueness and SAP format at the database level ---------------------


@pytest.mark.srs("FR-TEAM-7", scope="infrastructure")
def test_email_is_unique_regardless_of_letter_case():
    make(email="Asha.Patel@Example.com")
    with pytest.raises(IntegrityError), transaction.atomic():
        make(email="asha.patel@example.com")


@pytest.mark.srs("FR-TEAM-7", scope="infrastructure")
def test_sap_id_is_unique_platform_wide():
    make(email="a@example.com", sap_id="70123456")
    with pytest.raises(IntegrityError), transaction.atomic():
        make(email="b@example.com", sap_id="70123456")


@pytest.mark.srs("FR-TEAM-3", "AT-ACC-08", scope="infrastructure")
@pytest.mark.parametrize("sap_id", ["1234567", "1234567890123", "1234abcd", ""])
def test_sap_id_must_be_8_to_12_digits(sap_id):
    # Too long is refused by varchar(12) (DataError); too short, non-numeric or empty by the CHECK
    # constraint (IntegrityError). Either way the database refuses to store it.
    with pytest.raises((IntegrityError, DataError)), transaction.atomic():
        make(sap_id=sap_id)


@pytest.mark.srs("FR-TEAM-3", scope="infrastructure")
@pytest.mark.parametrize("sap_id", ["12345678", "123456789012"])
def test_sap_id_of_8_and_12_digits_is_accepted(sap_id):
    assert make(sap_id=sap_id).sap_id == sap_id


def test_accounts_without_a_sap_id_do_not_collide():
    make(email="ext1@example.com", participant_type=ParticipantType.EXTERNAL)
    make(email="ext2@example.com", participant_type=ParticipantType.EXTERNAL)
    assert Account.objects.filter(sap_id__isnull=True).count() == 2


def test_unique_user_id_is_absent_until_activation_but_unique_once_issued():
    make(email="one@example.com")
    make(email="two@example.com")  # two accounts without an ID are fine (issued on activation, FR-TEAM-17)
    Account.objects.filter(email="one@example.com").update(unique_user_id="TF26-00000001")
    with pytest.raises(IntegrityError), transaction.atomic():
        Account.objects.filter(email="two@example.com").update(unique_user_id="TF26-00000001")


# --- FR-RBAC-1, §6.1, FR-RBAC-14n: enumerations enforced by the database ------------------------------------


@pytest.mark.srs("FR-RBAC-1", scope="infrastructure")
def test_every_account_holds_exactly_one_valid_role():
    assert not Account._meta.get_field("role").many_to_many
    assert set(Role.values) == {
        "ADMIN",
        "COIN_MANAGER",
        "SIDEQUEST_MANAGER",
        "EVENT_COORDINATOR",
        "VOLUNTEER",
        "VENDOR",
        "PARTICIPANT",
    }
    assert rejected(role="SUPER_ADMIN")  # §2.1: there is no tier above Admin
    assert rejected(role=None)


def test_account_state_takes_only_the_srs_6_1_values():
    assert set(AccountState.values) == {"PENDING_OTP", "PENDING_APPROVAL", "ACTIVE", "REJECTED", "SUSPENDED"}
    assert rejected(state="DELETED")


@pytest.mark.srs("FR-RBAC-14n", scope="infrastructure")
def test_security_state_has_exactly_the_four_srs_values_and_defaults_to_none():
    assert set(SecurityState.values) == {
        "NONE",
        "PENDING_PASSWORD_SETUP",
        "MUST_CHANGE_PASSWORD",
        "FORCE_PASSWORD_RESET",
    }
    assert make().security_state == SecurityState.NONE
    assert rejected(security_state="LOCKED")


def test_participant_type_and_year_of_study_are_constrained():
    assert set(ParticipantType.values) == {"NMIMS", "EXTERNAL", "STAFF"}
    assert set(YearOfStudy.values) == {"1", "2", "3", "4", "5", "PG"}
    assert rejected(participant_type="ALUMNI")
    assert rejected(year_of_study="6")
    assert make(year_of_study=YearOfStudy.POSTGRADUATE).year_of_study == "PG"


# --- FR-DATA-20 / 22 / 24 -------------------------------------------------------------------------------


@pytest.mark.srs("FR-DATA-20", "FR-DATA-22", scope="infrastructure")
def test_created_and_updated_timestamps_are_recorded_timezone_aware():
    account = make()
    assert account.created_at.tzinfo is not None
    assert account.updated_at >= account.created_at


@pytest.mark.srs("FR-DATA-24", scope="infrastructure")
def test_account_self_references_are_real_foreign_keys():
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(cursor, Account._meta.db_table)
    fk_columns = {tuple(c["columns"]) for c in constraints.values() if c["foreign_key"]}
    assert ("security_state_set_by_id",) in fk_columns
    assert ("approved_by_id",) in fk_columns


def test_string_form_contains_no_personal_data():
    account = make(email="private@example.com", full_name="Private Person")
    assert "private" not in str(account).lower()


# --- Migrations ----------------------------------------------------------------------------------------


def test_models_and_migrations_are_in_sync():
    call_command("makemigrations", "--check", "--dry-run", verbosity=0)
