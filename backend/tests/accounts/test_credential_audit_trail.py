"""FR-RBAC-14m, end to end through the real endpoints and the real `create_first_admin` command.

SRS FR-RBAC-14m: "Account creation, setup-link issue and consumption, temporary-password issue, the forced
change, every later password change, and every Admin-forced reset must be audited with actor, target account,
mechanism and timestamp. The credential itself must never appear in the audit record."

Each scenario drives one real path, then asserts that its audit record names the actor (the signed-in account,
the account itself, or SYSTEM), the target account, the mechanism (the action code and/or its metadata) and a
timestamp. Every plaintext credential a scenario produces (setup token, OTP, reset token, temporary password,
the passwords people choose) and its stored hash is captured from the sent emails and responses and searched
for in every audit row.
"""

from __future__ import annotations

import io
import re
from datetime import timedelta

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import (
    Account,
    CredentialSetupToken,
    EmailOtp,
    PasswordResetToken,
    Role,
    SecurityState,
)
from apps.accounts.services import password as password_service
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account, campus, nmims_body
from tests.security.credential_sweep import audit_hits

pytestmark = pytest.mark.django_db
SYSTEM = audit.SYSTEM
ADMIN_ACCOUNTS = "/api/admin/accounts"
SETUP, CHANGE = "/api/auth/password/setup", "/api/auth/password/change"
RESET_REQUEST, RESET_VERIFY, RESET_COMPLETE = (
    f"/api/auth/password/reset/{step}" for step in ("request", "verify", "complete")
)
CHOSEN = "the password chosen by the owner"
SECOND = "a second password chosen later"
THIRD = "a third password after the reset"


@pytest.fixture(autouse=True)
def no_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _signed_in(person: Account, password: str = PASSWORD) -> Api:
    api = Api()
    assert api.login(person.email, password).status_code == 200
    return api


def _token() -> str:
    return re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)


def _otp() -> str:
    return re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)


def _entries(target: Account, *actions: AuditAction) -> list[AuditLog]:
    rows = AuditLog.objects.filter(target_type="account", target_id=str(target.pk)).order_by("id")
    if actions:
        rows = rows.filter(action__in=actions)
    return list(rows)


def _one(target: Account, action: AuditAction, *, nth: int = -1) -> AuditLog:
    rows = _entries(target, action)
    assert rows, f"no {action} record for account {target.pk}"
    return rows[nth]


def _check(entry: AuditLog, *, action: AuditAction, actor, target: Account, metadata: dict | None = None):
    """The four things FR-RBAC-14m asks of every record: actor, target, mechanism, timestamp."""
    assert entry.action == action  # the mechanism, as an enumerated code (FR-AUD-2)
    if actor in (SYSTEM, audit.ANONYMOUS):
        assert entry.actor_id is None and entry.actor_role == str(actor.role)
    else:
        assert entry.actor_id == actor.pk and entry.actor_role == actor.role
    assert (entry.target_type, entry.target_id) == ("account", str(target.pk))
    assert entry.created_at is not None
    assert abs(timezone.now() - entry.created_at) < timedelta(minutes=5)
    if metadata is not None:
        assert entry.metadata == metadata


# The sweep itself lives in tests/security/credential_sweep.py (shared with the suite-wide sweep).
_credential_hits = audit_hits


def _no_credential_in_any_audit_row(*secrets: str) -> None:
    """No plaintext credential given, and no stored hash (setup and reset tokens, OTPs, every account's
    password
    hash), appears in the audit log (FR-RBAC-14m: "The credential itself must never appear in the audit
    record"). See `_credential_hits` for exactly what is compared, and the self-test below for proof that
    each column is covered."""
    stored = {
        *CredentialSetupToken.objects.values_list("token_hash", flat=True),
        *PasswordResetToken.objects.values_list("token_hash", flat=True),
        *EmailOtp.objects.values_list("code_hash", flat=True),
        *Account.objects.values_list("password", flat=True),
    }
    forbidden = {x for x in (*secrets, *stored) if x}
    assert len(forbidden) >= len(secrets) and all(len(x) >= 6 for x in forbidden)
    assert AuditLog.objects.exists()
    assert not _credential_hits(forbidden)


def _setup(token: str, new: str = CHOSEN):
    return Api().post(SETUP, {"setup_token": token, "new_password": new, "new_password_confirm": new})


# --- Account creation and the setup link -------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14m")
def test_admin_creation_setup_link_issue_and_consumption_are_audited_without_the_token(sent):
    admin = account(role=Role.ADMIN)
    response = sent(
        lambda: _signed_in(admin).post(
            ADMIN_ACCOUNTS,
            {"name": "Coin Person", "email": "coin@techfiesta.test", "role": Role.COIN_MANAGER},
        )
    )
    assert response.status_code == 201
    created = Account.objects.get(pk=response.json()["account"]["id"])
    token = _token()

    made, issued = _entries(created, AuditAction.ACCOUNT_CREATED, AuditAction.SETUP_LINK_ISSUED)
    _check(
        made,
        action=AuditAction.ACCOUNT_CREATED,
        actor=admin,
        target=created,
        metadata={"role": "COIN_MANAGER", "mechanism": "setup_link"},
    )
    _check(issued, action=AuditAction.SETUP_LINK_ISSUED, actor=admin, target=created)
    assert made.correlation_id == issued.correlation_id

    assert _setup(token).status_code == 200
    consumed = _one(created, AuditAction.SETUP_LINK_CONSUMED)
    _check(consumed, action=AuditAction.SETUP_LINK_CONSUMED, actor=created, target=created)  # the owner
    changed = _one(created, AuditAction.PASSWORD_CHANGED)
    _check(
        changed,
        action=AuditAction.PASSWORD_CHANGED,
        actor=created,
        target=created,
        metadata={"mechanism": "setup"},
    )
    assert consumed.correlation_id == changed.correlation_id
    _no_credential_in_any_audit_row(token, CHOSEN, PASSWORD)


@pytest.mark.srs("FR-RBAC-14m")
def test_a_coordinators_volunteer_creation_is_audited_with_the_coordinator_as_actor(sent):
    coordinator = account(role=Role.EVENT_COORDINATOR)
    response = sent(
        lambda: _signed_in(coordinator).post(
            ADMIN_ACCOUNTS, {"name": "Vol Unteer", "email": "vol@techfiesta.test", "role": Role.VOLUNTEER}
        )
    )
    assert response.status_code == 201
    created = Account.objects.get(pk=response.json()["account"]["id"])
    made, issued = _entries(created, AuditAction.ACCOUNT_CREATED, AuditAction.SETUP_LINK_ISSUED)
    _check(
        made,
        action=AuditAction.ACCOUNT_CREATED,
        actor=coordinator,
        target=created,
        metadata={"role": "VOLUNTEER", "mechanism": "setup_link"},
    )
    _check(issued, action=AuditAction.SETUP_LINK_ISSUED, actor=coordinator, target=created)
    assert coordinator.role == Role.EVENT_COORDINATOR and made.actor_role == "EVENT_COORDINATOR"
    _no_credential_in_any_audit_row(_token())


@pytest.mark.srs("FR-RBAC-14m")
def test_the_first_admin_command_and_its_reissue_are_audited_with_system_as_actor(sent):
    def command(*args, **options):
        with_commit = sent(
            lambda: call_command(
                "create_first_admin", *args, stdout=io.StringIO(), stderr=io.StringIO(), **options
            )
        )
        return with_commit

    command(email="first@techfiesta.test", name="First Admin")
    first = Account.objects.get(email="first@techfiesta.test")
    first_token = _token()
    made, issued = _entries(first, AuditAction.ACCOUNT_CREATED, AuditAction.SETUP_LINK_ISSUED)
    _check(
        made,
        action=AuditAction.ACCOUNT_CREATED,
        actor=SYSTEM,
        target=first,
        metadata={"role": "ADMIN", "mechanism": "setup_link"},
    )
    _check(issued, action=AuditAction.SETUP_LINK_ISSUED, actor=SYSTEM, target=first)

    command(email="first@techfiesta.test", reissue_setup_link=True)
    reissued_token = _token()
    assert reissued_token != first_token
    reissue = _one(first, AuditAction.SETUP_LINK_ISSUED)
    assert reissue.pk != issued.pk
    _check(
        reissue, action=AuditAction.SETUP_LINK_ISSUED, actor=SYSTEM, target=first, metadata={"reissue": True}
    )

    assert _setup(reissued_token).status_code == 200
    _check(
        _one(first, AuditAction.SETUP_LINK_CONSUMED),
        action=AuditAction.SETUP_LINK_CONSUMED,
        actor=first,
        target=first,
    )
    _no_credential_in_any_audit_row(first_token, reissued_token, CHOSEN)


@pytest.mark.srs("FR-RBAC-14m")
def test_a_setup_link_reissued_through_the_api_is_audited_with_the_admin_as_actor(sent):
    admin, staff = account(role=Role.ADMIN), account(role=Role.SIDEQUEST_MANAGER)
    response = sent(
        lambda: _signed_in(admin).post(
            f"{ADMIN_ACCOUNTS}/{staff.pk}/credential-setup", {"mechanism": "SETUP_LINK"}
        )
    )
    assert response.status_code == 200
    token = _token()
    issued = _one(staff, AuditAction.SETUP_LINK_ISSUED)
    _check(issued, action=AuditAction.SETUP_LINK_ISSUED, actor=admin, target=staff)
    assert (issued.previous_status, issued.new_status) == (
        SecurityState.NONE,
        SecurityState.PENDING_PASSWORD_SETUP,
    )
    assert _setup(token).status_code == 200
    _check(
        _one(staff, AuditAction.SETUP_LINK_CONSUMED),
        action=AuditAction.SETUP_LINK_CONSUMED,
        actor=staff,
        target=staff,
    )
    _no_credential_in_any_audit_row(token, CHOSEN)


# --- Temporary password, the forced change, later changes, resets ------------------------------------------


@pytest.mark.srs("FR-RBAC-14m")
def test_temporary_password_issue_and_the_forced_change_are_audited_without_the_password(sent):
    admin, staff = account(role=Role.ADMIN), account(role=Role.VOLUNTEER)
    response = _signed_in(admin).post(
        f"{ADMIN_ACCOUNTS}/{staff.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    )
    assert response.status_code == 200
    temporary = response.json()["temporary_password"]
    issued = _one(staff, AuditAction.TEMPORARY_PASSWORD_ISSUED)
    _check(issued, action=AuditAction.TEMPORARY_PASSWORD_ISSUED, actor=admin, target=staff)
    assert set(issued.metadata) == {"expires_at"}
    assert (issued.previous_status, issued.new_status) == (
        SecurityState.NONE,
        SecurityState.MUST_CHANGE_PASSWORD,
    )

    forced = sent(lambda: _signed_in(staff, temporary).post(CHANGE, {"current": temporary, "next": CHOSEN}))
    assert forced.status_code == 200
    changed = _one(staff, AuditAction.PASSWORD_CHANGED)
    _check(
        changed,
        action=AuditAction.PASSWORD_CHANGED,
        actor=staff,
        target=staff,
        metadata={"mechanism": "change"},
    )
    cleared = _one(staff, AuditAction.SECURITY_STATE_CLEARED)  # what makes this the *forced* change
    _check(cleared, action=AuditAction.SECURITY_STATE_CLEARED, actor=staff, target=staff)
    assert (cleared.previous_status, cleared.new_status) == (
        SecurityState.MUST_CHANGE_PASSWORD,
        SecurityState.NONE,
    )
    assert cleared.correlation_id == changed.correlation_id
    _no_credential_in_any_audit_row(temporary, CHOSEN, PASSWORD)


@pytest.mark.srs("FR-RBAC-14m")
def test_a_later_password_change_is_audited_without_either_password(sent):
    staff = account(role=Role.COIN_MANAGER)
    response = sent(lambda: _signed_in(staff).post(CHANGE, {"current": PASSWORD, "next": SECOND}))
    assert response.status_code == 200
    changed = _one(staff, AuditAction.PASSWORD_CHANGED)
    _check(
        changed,
        action=AuditAction.PASSWORD_CHANGED,
        actor=staff,
        target=staff,
        metadata={"mechanism": "change"},
    )
    assert changed.source_address == "127.0.0.1"
    assert not _entries(staff, AuditAction.SECURITY_STATE_CLEARED)  # a plain change: no restriction involved
    _no_credential_in_any_audit_row(PASSWORD, SECOND)


@pytest.mark.srs("FR-RBAC-14m")
def test_a_password_reset_is_audited_with_its_mechanism_and_without_the_otp_or_token(sent):
    staff = account(role=Role.SIDEQUEST_MANAGER)
    anonymous = Api()
    sent(lambda: anonymous.post(RESET_REQUEST, {"id": staff.email}))
    code = _otp()
    verified = anonymous.post(RESET_VERIFY, {"id": staff.email, "otp": code})
    assert verified.status_code == 200
    reset_token = verified.json()["reset_token"]
    body = {"reset_token": reset_token, "new_password": THIRD, "new_password_confirm": THIRD}
    assert sent(lambda: anonymous.post(RESET_COMPLETE, body)).status_code == 200
    changed = _one(staff, AuditAction.PASSWORD_CHANGED)
    _check(
        changed,
        action=AuditAction.PASSWORD_CHANGED,
        actor=staff,
        target=staff,
        metadata={"mechanism": "reset"},
    )
    _check(
        _one(staff, AuditAction.OTP_ISSUED),
        action=AuditAction.OTP_ISSUED,
        actor=audit.ANONYMOUS,
        target=staff,
    )
    _no_credential_in_any_audit_row(code, reset_token, THIRD, PASSWORD)


@pytest.mark.srs("FR-RBAC-14m")
def test_an_admin_forced_reset_is_audited_with_actor_target_reason_and_its_clearing(sent):
    admin, staff = account(role=Role.ADMIN), account(role=Role.VOLUNTEER)
    response = _signed_in(admin).post(
        f"{ADMIN_ACCOUNTS}/{staff.pk}/force-password-reset", {"reason": "Phone lost at the venue"}
    )
    assert response.status_code == 200
    forced = _one(staff, AuditAction.FORCED_RESET)
    _check(forced, action=AuditAction.FORCED_RESET, actor=admin, target=staff)
    assert forced.reason == "Phone lost at the venue"
    assert (forced.previous_status, forced.new_status) == (
        SecurityState.NONE,
        SecurityState.FORCE_PASSWORD_RESET,
    )

    anonymous = Api()  # the owner recovers through the emailed reset (OD-30 b)
    sent(lambda: anonymous.post(RESET_REQUEST, {"id": staff.email}))
    code = _otp()
    reset_token = anonymous.post(RESET_VERIFY, {"id": staff.email, "otp": code}).json()["reset_token"]
    body = {"reset_token": reset_token, "new_password": THIRD, "new_password_confirm": THIRD}
    assert sent(lambda: anonymous.post(RESET_COMPLETE, body)).status_code == 200
    cleared = _one(staff, AuditAction.SECURITY_STATE_CLEARED)
    assert (cleared.previous_status, cleared.new_status) == (
        SecurityState.FORCE_PASSWORD_RESET,
        SecurityState.NONE,
    )
    mechanism = {"mechanism": "reset"}
    changed = _one(staff, AuditAction.PASSWORD_CHANGED)
    _check(changed, action=AuditAction.PASSWORD_CHANGED, actor=staff, target=staff, metadata=mechanism)
    _no_credential_in_any_audit_row(code, reset_token, THIRD, PASSWORD)


# --- The sweep itself, and a participant signup -----------------------------------------------------------

TOKEN = "S3cretToken_abcdefghijklmnop01"  # 30 characters: fits every column
assert len(TOKEN) == 30
CODE = "482916"


def _plant(**fields) -> None:
    audit.record(
        AuditAction.OTP_ISSUED,
        actor=SYSTEM,
        correlation_id=audit.new_correlation_id(),
        **{"target": ("account", "1"), **fields},
    )


@pytest.mark.parametrize(
    ("fields", "secret"),
    [
        ({"reason": f"see {TOKEN} for details"}, TOKEN),
        ({"metadata": {"a": {"b": [TOKEN]}}}, TOKEN),
        ({"target": ("account", TOKEN)}, TOKEN),
        ({"target": (TOKEN, "1")}, TOKEN),
        ({"actor_permission": TOKEN}, TOKEN),
        ({"event_ref": TOKEN}, TOKEN),
        ({"terminal_ref": TOKEN}, TOKEN),
        ({"previous_status": TOKEN}, TOKEN),
        ({"new_status": TOKEN}, TOKEN),
        ({"metadata": {"memo": CODE}}, CODE),
        ({"metadata": {"memo": int(CODE)}}, CODE),
        ({"metadata": {"note": f"the code is {CODE}."}}, CODE),
        ({"reason": f"code {CODE} sent"}, CODE),
        ({"target": ("account", CODE)}, CODE),
        ({"event_ref": CODE}, CODE),
    ],
)
def test_the_credential_sweep_finds_a_credential_planted_in_any_column(fields, secret):
    _plant()
    assert not _credential_hits({secret})
    _plant(**fields)
    assert _credential_hits({secret})


@pytest.mark.parametrize(
    "fields",
    [
        {"metadata": {"issued_at": f"2026-12-09T10:11:12.{CODE}+00:00"}},  # a microsecond equal to the code
        {"reason": f"reference {CODE}0 and 1{CODE}"},  # the digits inside longer numbers
        {"target": ("account", "4829")},
    ],
)
def test_the_credential_sweep_does_not_mistake_a_timestamp_or_a_longer_number_for_a_short_credential(fields):
    _plant(**fields)
    assert not _credential_hits({CODE})


def test_the_credential_sweep_finds_a_stored_hash_in_an_audit_row():
    person = account()
    _plant(reason=f"hash {person.password}")
    assert _credential_hits({person.password})


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_a_participant_signup_is_audited_with_actor_target_and_mechanism_and_no_password(sent):
    """Participant signup is outside FR-RBAC-14m's list (account creation by Admin, staff credentials), so it
    carries no FR-RBAC-14m marker; it is infrastructure evidence for FR-AUD-1 only."""
    campus()
    body = nmims_body(password="a participant's own long password")
    api = Api()
    assert sent(lambda: api.post("/api/auth/signup/nmims", body)).status_code == 201
    created = Account.objects.get(email=body["email"])
    code = _otp()
    assert api.post("/api/auth/otp/verify", {"email": body["email"], "otp": code}).status_code == 200

    signup = _one(created, AuditAction.SIGNUP)
    _check(
        signup,
        action=AuditAction.SIGNUP,
        actor=created,
        target=created,
        metadata={"participant_type": "NMIMS"},
    )
    assert signup.participant_id == created.pk and signup.new_status == "PENDING_OTP"
    assert signup.actor_role == Role.PARTICIPANT and signup.source_address == "127.0.0.1"
    verified = _one(created, AuditAction.OTP_VERIFIED)
    _check(verified, action=AuditAction.OTP_VERIFIED, actor=created, target=created)
    assert (verified.previous_status, verified.new_status) == ("PENDING_OTP", "ACTIVE")
    _no_credential_in_any_audit_row(body["password"], code)
