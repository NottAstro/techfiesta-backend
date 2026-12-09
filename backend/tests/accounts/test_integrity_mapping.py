"""Which unique constraint a concurrent duplicate violated, and what each creation path does with it
(Milestone A, R7).

`apps/accounts/integrity.violated_fields` maps by constraint name, never by message text. The email and SAP
constraints become field errors (`create_staff_account`, `signup_nmims`) or a refusal (`create_first_admin`);
every other `IntegrityError` is re-raised, so an unrelated database fault is never reported as a taken email.
The duplicates here are real database errors: the services are called directly, which skips the serializers'
earlier checks exactly as a concurrent request that commits between check and insert does.
"""

from __future__ import annotations

import pytest
from django.db import IntegrityError, connection, transaction

from apps.accounts import integrity
from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.accounts.serializers import EMAIL_TAKEN, SAP_TAKEN
from apps.accounts.services import first_admin, signup, staff_accounts
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import PASSWORD, Api, account, campus, nmims_body, refused

pytestmark = pytest.mark.django_db


class _Cause(Exception):
    """Stands in for the driver's error: carries `diag.constraint_name` as psycopg's does."""

    def __init__(self, name: str | None) -> None:
        super().__init__("driver error")
        self.diag = type("Diag", (), {"constraint_name": name})()


def _integrity_error(name: str | None, *, with_cause: bool = True) -> IntegrityError:
    exc = IntegrityError("duplicate key value violates unique constraint")
    if with_cause:
        exc.__cause__ = _Cause(name)
    return exc


def _state() -> tuple:
    return (Account.objects.count(), AuditLog.objects.count(), EmailLog.objects.count())


# --- violated_fields ----------------------------------------------------------------------------------------


@pytest.mark.srs("FR-DATA-1", scope="infrastructure")
def test_the_constraint_names_in_the_code_exist_in_the_database():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'accounts_account'::regclass"
            " UNION SELECT indexname FROM pg_indexes WHERE tablename = 'accounts_account'"
        )  # a unique index (the case-insensitive email) is reported by its index name
        names = {row[0] for row in cursor.fetchall()}
    assert integrity.EMAIL_CONSTRAINTS <= names and integrity.SAP_CONSTRAINTS <= names


@pytest.mark.parametrize(
    ("name", "fields"),
    [
        ("accounts_account_email_key", {"email"}),
        ("accounts_account_email_ci_unique", {"email"}),
        ("accounts_account_sap_id_key", {"sap"}),
        ("accounts_account_unique_user_id_key", set()),
        ("accounts_account_active_participant_has_uid", set()),
        ("", set()),
        (None, set()),
    ],
)
def test_violated_fields_maps_by_constraint_name(name, fields):
    assert integrity.violated_fields(_integrity_error(name)) == fields


def test_violated_fields_ignores_message_text_and_a_missing_cause():
    assert integrity.violated_fields(IntegrityError("duplicate key ... accounts_account_email_key")) == set()
    assert integrity.violated_fields(_integrity_error(None, with_cause=False)) == set()


def test_real_database_duplicates_are_mapped_to_their_fields():
    first = Account.objects.create_account(
        "Real.Dup@example.com",
        password=PASSWORD,
        full_name="One",
        sap_id="70001111222",
        **{**EXTERNAL, "participant_type": ParticipantType.NMIMS},
    )

    def duplicate(email, sap=None):
        with pytest.raises(IntegrityError) as raised, transaction.atomic():
            Account.objects.create_account(
                email,
                password=PASSWORD,
                full_name="Dup",
                sap_id=sap,
                **{
                    **EXTERNAL,
                    "participant_type": ParticipantType.NMIMS if sap else ParticipantType.EXTERNAL,
                },
            )
        return integrity.violated_fields(raised.value)

    assert duplicate(first.email) == {"email"}  # the exact duplicate
    assert duplicate("real.dup@example.com") == {"email"}  # differs only in case: the case-insensitive index
    assert duplicate("someone-else@example.com", "70001111222") == {"sap"}


# --- create_staff_account -----------------------------------------------------------------------------------

EXTERNAL = {
    "role": Role.PARTICIPANT,
    "participant_type": ParticipantType.EXTERNAL,
    "state": AccountState.PENDING_OTP,
}
STAFF = {"name": "New Person", "email": "new.person@example.com", "role": Role.VOLUNTEER, "phone": ""}


@pytest.mark.srs("FR-RBAC-14a", scope="infrastructure")
@pytest.mark.parametrize("taken", ["new.person@example.com", "New.Person@example.com"])
def test_a_concurrent_duplicate_staff_email_is_a_field_error_and_writes_nothing(taken):
    admin = account(role=Role.ADMIN)
    account_with_email = Account.objects.create_account(
        taken, password=PASSWORD, full_name="Earlier", **EXTERNAL
    )
    before = _state()
    with pytest.raises(ApiError) as raised:
        staff_accounts.create_staff_account(STAFF, actor=admin, source_address=None)
    assert (raised.value.status, raised.value.code) == (400, "VALIDATION_FAILED")
    assert raised.value.errors == {"email": EMAIL_TAKEN}
    assert (
        _state() == before
        and Account.objects.filter(email__iexact=STAFF["email"]).get() == account_with_email
    )


@pytest.mark.srs("FR-RBAC-14a", scope="infrastructure")
def test_a_duplicate_staff_email_through_the_endpoint_is_the_same_field_error(monkeypatch):
    api = Api()
    assert api.login(account(role=Role.ADMIN).email).status_code == 200
    real = Account.objects.create_staff_account

    def racing(email, **kwargs):  # another request commits the same email between the check and the insert
        Account.objects.create_account(email, password=PASSWORD, full_name="Other", **EXTERNAL)
        return real(email, **kwargs)

    monkeypatch.setattr(Account.objects, "create_staff_account", racing)
    body = refused(
        api.post(
            "/api/admin/accounts", {"name": "X Person", "email": "race@example.com", "role": "VOLUNTEER"}
        ),
        400,
        "VALIDATION_FAILED",
    )
    assert body["errors"] == {"email": EMAIL_TAKEN}


def _other_failures():
    return [
        pytest.param(lambda: _integrity_error("accounts_account_unique_user_id_key"), id="other-constraint"),
        pytest.param(lambda: _integrity_error(None), id="no-constraint-name"),
        pytest.param(lambda: _integrity_error(None, with_cause=False), id="no-driver-cause"),
        pytest.param(lambda: IntegrityError("accounts_account_email_key"), id="name-only-in-the-message"),
    ]


@pytest.mark.srs("FR-RBAC-14a", scope="infrastructure")
@pytest.mark.parametrize("make", _other_failures())
def test_create_staff_account_re_raises_any_other_integrity_error(monkeypatch, make):
    admin = account(role=Role.ADMIN)

    def broken(*args, **kwargs):
        raise make()

    monkeypatch.setattr(Account.objects, "create_staff_account", broken)
    with pytest.raises(IntegrityError):
        staff_accounts.create_staff_account(STAFF, actor=admin, source_address=None)


def _real_check_violation(*args, **kwargs):
    """A real database refusal that is not a duplicate: an ACTIVE participant without a Unique User ID."""
    with transaction.atomic():  # built directly: `create_account` may itself be the patched function
        Account(
            email="check@example.com",
            full_name="x",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.EXTERNAL,
            state=AccountState.ACTIVE,
        ).save()


@pytest.mark.srs("FR-RBAC-14a", scope="infrastructure")
def test_a_real_non_duplicate_database_refusal_is_not_reported_as_a_taken_email(monkeypatch):
    admin = account(role=Role.ADMIN)
    monkeypatch.setattr(Account.objects, "create_staff_account", _real_check_violation)
    with pytest.raises(IntegrityError) as raised:
        staff_accounts.create_staff_account(STAFF, actor=admin, source_address=None)
    assert integrity.constraint_name(raised.value) == "accounts_account_active_participant_has_uid"


def test_a_non_duplicate_failure_through_the_endpoint_is_a_server_error_not_a_taken_email(monkeypatch):
    api = Api()
    assert api.login(account(role=Role.ADMIN).email).status_code == 200
    monkeypatch.setattr(Account.objects, "create_staff_account", _real_check_violation)
    refused(
        api.post("/api/admin/accounts", {"name": "X Person", "email": "x1@example.com", "role": "VOLUNTEER"}),
        500,
        "SERVER_ERROR",
    )


# --- signup -------------------------------------------------------------------------------------------------


def _signup_data(**overrides) -> dict:
    data = nmims_body(**overrides)
    data["campus"] = campus()  # the serializer hands the service the Campus row
    data.pop("consent")
    data.pop("campusOther")
    return data


@pytest.mark.srs("FR-TEAM-4", scope="infrastructure")
def test_a_concurrent_duplicate_sap_id_is_the_sap_field_error():
    account(sap="70002222333")
    before = _state()
    with pytest.raises(ApiError) as raised:
        signup.signup_nmims(_signup_data(sap="70002222333"), source_address=None)
    assert (raised.value.status, raised.value.code) == (400, "VALIDATION_FAILED")
    assert raised.value.errors == {"sap": SAP_TAKEN}
    assert _state() == before


@pytest.mark.srs("FR-TEAM-4", scope="infrastructure")
@pytest.mark.parametrize("variant", ["exact", "case-insensitive"])
def test_a_concurrent_duplicate_signup_email_is_the_email_field_error(variant):
    taken = Account.objects.create_account(
        "Asha.Taken@nmims.test", password=PASSWORD, full_name="Earlier", **EXTERNAL
    )
    email = "Asha.Taken@nmims.test" if variant == "exact" else "asha.taken@nmims.test"
    before = _state()
    with pytest.raises(ApiError) as raised:
        signup.signup_nmims(_signup_data(email=email), source_address=None)
    assert raised.value.errors == {"email": EMAIL_TAKEN} and raised.value.status == 400
    assert _state() == before and Account.objects.get(email__iexact=email) == taken


@pytest.mark.srs("FR-TEAM-4", scope="infrastructure")
def test_a_duplicate_of_both_email_and_sap_names_the_first_the_database_reports_only():
    account(sap="70003333444")
    existing = Account.objects.get(sap_id="70003333444")
    with pytest.raises(ApiError) as raised:
        signup.signup_nmims(_signup_data(email=existing.email, sap="70003333444"), source_address=None)
    assert set(raised.value.errors) in ({"email"}, {"sap"})  # the database reports one violation per insert


@pytest.mark.srs("FR-TEAM-4", scope="infrastructure")
@pytest.mark.parametrize("make", _other_failures())
def test_signup_re_raises_any_other_integrity_error(monkeypatch, make):
    def broken(*args, **kwargs):
        raise make()

    monkeypatch.setattr(Account.objects, "create_account", broken)
    with pytest.raises(IntegrityError):
        signup.signup_nmims(_signup_data(), source_address=None)


@pytest.mark.srs("FR-TEAM-4", scope="infrastructure")
def test_a_real_non_duplicate_refusal_during_signup_is_not_reported_as_a_taken_field(monkeypatch):
    monkeypatch.setattr(Account.objects, "create_account", _real_check_violation)
    with pytest.raises(IntegrityError) as raised:
        signup.signup_nmims(_signup_data(), source_address=None)
    assert integrity.constraint_name(raised.value) == "accounts_account_active_participant_has_uid"


# --- create_first_admin -------------------------------------------------------------------------------------


def _racing_first_admin(monkeypatch):
    """Another operator's insert of the same email lands after the pre-check and before ours."""
    real = first_admin.create_account_with_setup_link

    def racing(email, name, *args, **kwargs):
        Account.objects.create_account(email, password=PASSWORD, full_name="Other", **EXTERNAL)
        return real(email, name, *args, **kwargs)

    monkeypatch.setattr(first_admin, "create_account_with_setup_link", racing)


@pytest.mark.srs("FR-RBAC-2", scope="infrastructure")
def test_a_concurrent_duplicate_email_during_first_admin_creation_is_a_refusal_not_a_crash(monkeypatch):
    _racing_first_admin(monkeypatch)
    before = _state()
    with pytest.raises(first_admin.FirstAdminRefused) as raised:
        first_admin.create_first_admin("first@example.com", "First Admin")
    assert str(raised.value) == "That email address is already in use; nothing was changed."
    assert _state() == before  # the whole creation rolled back, the racing account included
    assert not Account.objects.filter(role=Role.ADMIN).exists()


@pytest.mark.srs("FR-RBAC-2", scope="infrastructure")
def test_the_command_reports_the_duplicate_as_a_command_error(monkeypatch):
    from django.core.management import CommandError, call_command

    _racing_first_admin(monkeypatch)
    with pytest.raises(CommandError, match="already in use; nothing was changed"):
        call_command("create_first_admin", email="first@example.com", name="First Admin")


@pytest.mark.srs("FR-RBAC-2", scope="infrastructure")
@pytest.mark.parametrize("make", _other_failures())
def test_create_first_admin_re_raises_any_other_integrity_error(monkeypatch, make):
    def broken(*args, **kwargs):
        raise make()

    monkeypatch.setattr(first_admin, "create_account_with_setup_link", broken)
    with pytest.raises(IntegrityError):
        first_admin.create_first_admin("first@example.com", "First Admin")


@pytest.mark.srs("FR-RBAC-2", scope="infrastructure")
def test_a_real_non_duplicate_refusal_during_first_admin_creation_is_not_called_a_taken_email(monkeypatch):
    monkeypatch.setattr(first_admin, "create_account_with_setup_link", _real_check_violation)
    with pytest.raises(IntegrityError) as raised:
        first_admin.create_first_admin("first@example.com", "First Admin")
    assert integrity.constraint_name(raised.value) == "accounts_account_active_participant_has_uid"
