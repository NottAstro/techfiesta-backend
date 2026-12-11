"""Phase 2 fix batch: R-7 / SD-97, AUD-29, AUD-17, OD-41, AUD-30 (and the AUD-32 / DR-4 unit-level parts).

Each test names the mutation it catches: the pre-fix behaviour it fails against. The two-connection AUD-32
race is in `backend/tests_committed/test_force_reset_admin_races.py` (own session and database).
"""

from __future__ import annotations

import uuid

import pytest
from django.core import mail

from apps.accounts import credentials, passwords, storage, throttles, views
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    CredentialSetupToken,
    PasswordResetToken,
    Role,
    SecurityState,
)
from apps.accounts.services import approval, profile, staff_accounts, staff_credentials
from apps.accounts.services import password as password_service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from tests.accounts.auth_api import PASSWORD, Api, account, campus, last_code, nmims_body, refused

pytestmark = pytest.mark.django_db
NEW = "a brand new password"
COMPLETE = "/api/auth/password/reset/complete"
CREDENTIAL_SETUP = "/api/admin/accounts/{}/credential-setup"
TEMPORARY = "TEMPORARY_PASSWORD"
EQUALS_TEMPORARY = "Choose a password different from your temporary password."


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _admin() -> tuple[Account, Api]:
    admin = account(role=Role.ADMIN)
    api = Api()
    assert api.login(admin.email).status_code == 200
    return admin, api


def _stale(actor_role: str, /, **now) -> Account:
    """An actor instance as loaded at the start of a request, whose stored row then changes (`now`): what a
    queued operation holds when it finally gets its locks."""
    actor = account(role=actor_role)
    Account.objects.filter(pk=actor.pk).update(**now)
    return actor  # still carries the old role, state and security state


def _audits(action: str):
    return AuditLog.objects.filter(action=action)


# --- R-7 / SD-97: no self-issued temporary password -----------------------------------------------


def test_r7_an_admin_cannot_issue_themselves_a_temporary_password_and_nothing_changes():
    """Mutation: remove the `account_id == actor.pk` refusal in `issue_credentials` (the issue succeeds)."""
    admin, api = _admin()
    hash_before = admin.password
    sessions = AccountSession.objects.filter(account=admin).count()
    audits, tokens = AuditLog.objects.count(), CredentialSetupToken.objects.count()
    body = refused(api.post(CREDENTIAL_SETUP.format(admin.pk), {"mechanism": TEMPORARY}), 403, "FORBIDDEN")
    assert "yourself" in body["message"]
    admin.refresh_from_db()
    assert admin.security_state == SecurityState.NONE and admin.password == hash_before
    assert AccountSession.objects.filter(account=admin).count() == sessions
    assert AuditLog.objects.count() == audits and CredentialSetupToken.objects.count() == tokens
    assert api.get("/api/auth/me").status_code == 200  # its session was not ended


def test_r7_an_admin_may_still_issue_a_temporary_password_to_another_admin():
    """Guard against over-blocking: the refusal is for oneself only."""
    _, api = _admin()
    other = account(role=Role.ADMIN)
    response = api.post(CREDENTIAL_SETUP.format(other.pk), {"mechanism": TEMPORARY})
    assert response.status_code == 200, response.content
    assert response.json()["temporary_password"]
    other.refresh_from_db()
    assert other.security_state == SecurityState.MUST_CHANGE_PASSWORD


def test_r7_is_self_is_true_only_on_the_signed_in_accounts_own_row():
    """Mutation: drop `is_self` from `account_summary` (the key is missing), or compute it for every row."""
    admin, api = _admin()
    other = account(role=Role.VOLUNTEER)
    rows = {row["id"]: row for row in api.get("/api/admin/accounts").json()["results"]}
    assert rows[admin.pk]["is_self"] is True
    assert rows[other.pk]["is_self"] is False
    assert sum(row["is_self"] for row in rows.values()) == 1


# --- AUD-29: a new password may not equal the temporary one ---------------------------------------


@pytest.mark.srs("FR-RBAC-14i", scope="infrastructure")
def test_aud29_a_reset_to_the_temporary_password_is_refused_and_the_token_stays_usable():
    """Mutation: remove the `check_password` refusal from `passwords.write_password` (the reset then clears
    `MUST_CHANGE_PASSWORD` while keeping the temporary password, and consumes the token)."""
    staff = account(role=Role.VOLUNTEER, security=SecurityState.MUST_CHANGE_PASSWORD)  # password = PASSWORD
    token, _ = credentials.issue_reset_token(staff)
    body = refused(
        Api().post(
            COMPLETE, {"reset_token": token, "new_password": PASSWORD, "new_password_confirm": PASSWORD}
        ),
        400,
        "VALIDATION_FAILED",
    )
    assert body["errors"] == {"new_password": EQUALS_TEMPORARY}
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.MUST_CHANGE_PASSWORD and staff.check_password(PASSWORD)
    assert staff.password_changed_at is None
    assert PasswordResetToken.objects.get(account=staff).consumed_at is None  # rolled back: still usable
    done = Api().post(COMPLETE, {"reset_token": token, "new_password": NEW, "new_password_confirm": NEW})
    assert done.status_code == 200, done.content
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE and staff.check_password(NEW)


def test_aud29_the_writer_names_the_field_the_caller_passes_and_writes_nothing():
    """Mutation: remove the `password_field` argument (TypeError) or the refusal in `write_password`."""
    staff = account(role=Role.VOLUNTEER, security=SecurityState.MUST_CHANGE_PASSWORD)
    audits = AuditLog.objects.count()
    with pytest.raises(ApiError) as raised:
        passwords.write_password(
            staff,
            PASSWORD,
            mechanism=passwords.Mechanism.CHANGE,
            actor=staff,
            correlation_id=uuid.uuid4(),
            password_field="next",
        )
    assert (raised.value.status, raised.value.errors) == (400, {"next": EQUALS_TEMPORARY})
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.MUST_CHANGE_PASSWORD and AuditLog.objects.count() == audits


def test_aud29_a_change_to_the_temporary_password_is_refused_and_a_different_one_works():
    """Mutation: as above, for the change path (`next` field), now refused inside `write_password`."""
    staff = account(role=Role.VOLUNTEER, security=SecurityState.MUST_CHANGE_PASSWORD)
    with pytest.raises(ApiError) as raised:
        password_service.change_password(staff, PASSWORD, PASSWORD, source_address=None)
    assert (raised.value.status, raised.value.errors) == (400, {"next": EQUALS_TEMPORARY})
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.MUST_CHANGE_PASSWORD and staff.check_password(PASSWORD)
    password_service.change_password(staff, PASSWORD, NEW, source_address=None)
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE and staff.check_password(NEW)


def test_aud29_a_reset_to_the_same_password_is_fine_when_no_temporary_password_is_held():
    """The refusal is for `MUST_CHANGE_PASSWORD` only: an ordinary reset may reuse the current password."""
    person = account(role=Role.VOLUNTEER)
    token, _ = credentials.issue_reset_token(person)
    done = Api().post(
        COMPLETE, {"reset_token": token, "new_password": PASSWORD, "new_password_confirm": PASSWORD}
    )
    assert done.status_code == 200, done.content


# --- AUD-17: a missing ID document file is a 404 --------------------------------------------------


@pytest.fixture
def applicant_with_document(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    person = account()  # an external participant
    Account.objects.filter(pk=person.pk).update(id_document_ref=f"id-documents/{'0' * 32}.png")
    return person


def test_aud17_a_stored_reference_whose_file_is_missing_is_a_404(applicant_with_document, monkeypatch):
    """Mutation: let `FileNotFoundError` escape the view (500 `SERVER_ERROR`)."""
    logged: list[tuple] = []
    monkeypatch.setattr(views.logger, "warning", lambda *args, **kwargs: logged.append(args))
    _, api = _admin()
    refused(api.get(f"/api/admin/accounts/{applicant_with_document.pk}/id-document"), 404, "NOT_FOUND")
    assert logged and applicant_with_document.pk in logged[0]  # the pk is logged ...
    assert all("0" * 32 not in str(part) for part in logged[0])  # ... never the file name


def test_aud17_another_oserror_stays_a_500(applicant_with_document, monkeypatch):
    """Mutation: catch `OSError` instead of `FileNotFoundError` (a permission fault would read as a 404)."""

    def denied(name):
        raise PermissionError("denied")

    monkeypatch.setattr(storage, "open_id_document", denied)
    _, api = _admin()
    refused(api.get(f"/api/admin/accounts/{applicant_with_document.pk}/id-document"), 500, "SERVER_ERROR")


# --- OD-41: activation ends the pending-state sessions --------------------------------------------


def test_od41_verifying_the_signup_otp_ends_the_pending_sessions_of_an_nmims_account(sent):
    """Mutation: remove `invalidate_account_sessions` from `signup.verify_signup_otp`."""
    campus()  # the neutral test campus every NMIMS signup needs (SD-13)
    body = nmims_body()
    assert sent(lambda: Api().post("/api/auth/signup/nmims", body)).status_code == 201
    code = last_code()
    pending = Api()
    assert pending.login(body["email"]).status_code == 200  # a restricted session while PENDING_OTP
    person = Account.objects.get(email=body["email"])
    assert AccountSession.objects.filter(account=person).count() == 1
    assert Api().post("/api/auth/otp/verify", {"email": body["email"], "otp": code}).status_code == 200
    person.refresh_from_db()
    assert person.state == AccountState.ACTIVE
    assert AccountSession.objects.filter(account=person).count() == 0
    refused(pending.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    assert Api().login(body["email"]).status_code == 200  # the user signs in again


def test_od41_approval_ends_the_pending_sessions_of_an_external_account(sent):
    """Mutation: remove `invalidate_account_sessions` from `approval.decide`."""
    applicant = account(state=AccountState.PENDING_APPROVAL)
    pending = Api()
    assert pending.login(applicant.email).status_code == 200
    assert AccountSession.objects.filter(account=applicant).count() == 1
    _, admin = _admin()
    response = sent(
        lambda: admin.post(
            f"/api/admin/accounts/external/{applicant.pk}/decision",
            {"decision": "APPROVE", "reason": "Checked the ID"},
        )
    )
    assert response.status_code == 200, response.content
    assert AccountSession.objects.filter(account=applicant).count() == 0
    refused(pending.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    assert admin.get("/api/auth/me").status_code == 200  # the deciding Admin's own session is untouched
    assert mail.outbox  # the approval email still went out


# --- AUD-30: the actor is re-read under the locks -------------------------------------------------


def _suspend(target: Account, actor: Account):
    return staff_accounts.suspend(target.pk, reason="Policy", actor=actor, source_address=None)


@pytest.mark.parametrize(
    "now",
    [
        {"role": Role.VOLUNTEER},  # demoted while the request queued
        {"state": AccountState.SUSPENDED},
        {"security_state": SecurityState.FORCE_PASSWORD_RESET},
    ],
)
def test_aud30_a_demoted_suspended_or_restricted_actors_queued_operations_are_refused(now):
    """Mutation: judge the request-start actor instead of re-reading it after `lock_admin_set()`."""
    stale = _stale(Role.ADMIN, **now)
    target = account(role=Role.VOLUNTEER)
    other = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    audits = AuditLog.objects.count()
    for call in (
        lambda: _suspend(target, stale),
        lambda: staff_accounts.reinstate(other.pk, reason="x", actor=stale, source_address=None),
        lambda: staff_accounts.change_role(
            target.pk, role=Role.COIN_MANAGER, reason="x", actor=stale, source_address=None
        ),
        lambda: staff_credentials.issue_credentials(target.pk, TEMPORARY, actor=stale, source_address=None),
        lambda: staff_credentials.force_reset(target.pk, reason="x", admin=stale, source_address=None),
    ):
        with pytest.raises(ApiError) as raised:
            call()
        assert (raised.value.status, str(raised.value.code)) == (403, "FORBIDDEN")
    target.refresh_from_db()
    other.refresh_from_db()
    assert (target.state, target.role, target.security_state) == (
        AccountState.ACTIVE,
        Role.VOLUNTEER,
        SecurityState.NONE,
    )
    assert other.state == AccountState.SUSPENDED and AuditLog.objects.count() == audits


def test_aud30_the_audit_actor_role_is_the_re_read_role_not_the_request_start_one():
    """Mutation: pass the request-start actor to `audit.record` (it would read `ADMIN`)."""
    # Deliberate change, ED-C16 (SD-122): a Coordinator may no longer suspend a Volunteer, so the re-read now
    # refuses the Admin-looking stale instance and records nothing.
    stale = _stale(Role.EVENT_COORDINATOR)
    Account.objects.filter(pk=stale.pk).update(role=Role.EVENT_COORDINATOR)
    stale.role = Role.ADMIN  # the instance the request started with says Admin; the row says Coordinator
    target = account(role=Role.VOLUNTEER)
    with pytest.raises(ApiError) as raised:
        _suspend(target, stale)
    assert (raised.value.status, str(raised.value.code)) == (403, "FORBIDDEN")
    assert not _audits(AuditAction.ACCOUNT_SUSPENDED).filter(target_id=str(target.pk)).exists()


def test_aud30_scope_is_judged_on_the_re_read_role():
    """Mutation: apply the Coordinator scope check to the request-start actor (an Admin-looking instance)."""
    stale = _stale(Role.EVENT_COORDINATOR)
    stale.role = Role.ADMIN
    target = account(role=Role.COIN_MANAGER)  # outside a Coordinator's authority
    with pytest.raises(ApiError) as raised:
        _suspend(target, stale)
    assert (raised.value.status, str(raised.value.code)) == (403, "FORBIDDEN")
    target.refresh_from_db()
    assert target.state == AccountState.ACTIVE


def test_aud30_a_stale_admin_cannot_approve_an_applicant():
    """Mutation: skip the actor re-read in `approval.decide`."""
    stale = _stale(Role.ADMIN, role=Role.VOLUNTEER)
    applicant = account(state=AccountState.PENDING_APPROVAL)
    audits = AuditLog.objects.count()
    with pytest.raises(ApiError) as raised:
        approval.decide(applicant.pk, approve=True, reason="ok", admin=stale, source_address=None)
    assert (raised.value.status, str(raised.value.code)) == (403, "FORBIDDEN")
    applicant.refresh_from_db()
    assert applicant.state == AccountState.PENDING_APPROVAL and applicant.unique_user_id is None
    assert AuditLog.objects.count() == audits


@pytest.mark.parametrize(
    "now",
    [
        {"role": Role.VOLUNTEER},
        {"state": AccountState.SUSPENDED},
        {"security_state": SecurityState.FORCE_PASSWORD_RESET},
    ],
)
def test_aud30_a_stale_admins_queued_settings_update_is_refused_and_writes_nothing(now):
    """Mutation: judge the request-start actor in `festival.service.update_settings`."""
    from apps.festival import service as festival
    from apps.festival.models import PlatformSettings, PlatformSettingsHistory

    stale = _stale(Role.ADMIN, **now)
    current = PlatformSettings.objects.get(pk=1)
    field = festival.SETTING_FIELDS[0]
    audits, history = AuditLog.objects.count(), PlatformSettingsHistory.objects.count()
    with pytest.raises(ApiError) as raised:
        festival.update_settings(
            {field: getattr(current, field) + 1},
            expected_version=current.version,
            actor=stale,
            reason="x",
            correlation_id=uuid.uuid4(),
        )
    assert (raised.value.status, str(raised.value.code)) == (403, "FORBIDDEN")
    after = PlatformSettings.objects.get(pk=1)
    assert after.version == current.version and getattr(after, field) == getattr(current, field)
    assert AuditLog.objects.count() == audits and PlatformSettingsHistory.objects.count() == history


def test_aud30_a_demoted_admin_cannot_create_an_admin_and_nothing_is_written():
    """Mutation: skip the actor re-read in `create_staff_account`."""
    stale = _stale(Role.ADMIN, role=Role.EVENT_COORDINATOR)
    accounts, audits = Account.objects.count(), AuditLog.objects.count()
    data = {"email": "new.admin@example.test", "name": "New Admin", "role": Role.ADMIN}
    with pytest.raises(ApiError) as raised:
        staff_accounts.create_staff_account(data, actor=stale, source_address=None)
    assert (raised.value.status, str(raised.value.code)) == (403, "FORBIDDEN")
    assert Account.objects.count() == accounts and AuditLog.objects.count() == audits


def test_aud30_staff_creation_audit_actor_role_is_the_re_read_role():
    """Mutation: pass the request-start actor to `audit.record` in `create_staff_account`."""
    stale = _stale(Role.EVENT_COORDINATOR)
    stale.role = Role.ADMIN  # the instance says Admin; the row says Coordinator
    data = {"email": "new.vol@example.test", "name": "New Volunteer", "role": Role.VOLUNTEER}
    # Deliberate change, ED-C16 (SD-122): the re-read Coordinator may not create; refused, nothing recorded.
    with pytest.raises(ApiError) as raised:
        staff_accounts.create_staff_account(data, actor=stale, source_address=None)
    assert (raised.value.status, str(raised.value.code)) == (403, "FORBIDDEN")
    assert not _audits(AuditAction.ACCOUNT_CREATED).exists()


def test_aud30_a_current_admin_still_acts_normally():
    """Guard against over-blocking: an active, unrestricted Admin is accepted by every re-read."""
    admin = account(role=Role.ADMIN)
    target = account(role=Role.VOLUNTEER)
    assert _suspend(target, admin).state == AccountState.SUSPENDED
    entry = _audits(AuditAction.ACCOUNT_SUSPENDED).get(target_id=str(target.pk))
    assert entry.actor_role == Role.ADMIN


# --- DR-4: the profile OTP-request allowance is reserved before the row lock ----------------------


def test_dr4_a_profile_otp_request_is_reserved_before_the_row_lock_and_a_wrong_password_spends_none(
    monkeypatch,
):
    """Mutation: restore `consume(...)` inside `_request_change` (a store call under the account row lock):
    the recorded order then reads `["locked", "otp"]`."""
    person = account(sap="70011112222")
    key = f"profile:{person.pk}"
    events: list[str] = []
    original_increment = throttles.AttemptLimiter._increment
    original_refuse = profile._refuse_state

    def increment(self, cache_key, *, timeout):
        if self.scope is throttles.OTP_REQUESTS_PER_ACCOUNT:
            events.append("otp")
        return original_increment(self, cache_key, timeout=timeout)

    def refuse(*args, **kwargs):  # the first thing `update_profile` does once it holds the row lock
        events.append("locked")
        return original_refuse(*args, **kwargs)

    monkeypatch.setattr(throttles.AttemptLimiter, "_increment", increment)
    monkeypatch.setattr(profile, "_refuse_state", refuse)
    limiter = throttles.AttemptLimiter(throttles.OTP_REQUESTS_PER_ACCOUNT)
    wrong = {"current": "not the password", "email": "other.address@example.com"}
    with pytest.raises(ApiError):
        profile.update_profile(person, wrong, source_address=None)
    assert limiter.check(key).count == 0  # the unit was refunded: a wrong password spends none
    events.clear()
    profile.update_profile(
        person, {"current": PASSWORD, "email": "other.address@example.com"}, source_address=None
    )
    assert limiter.check(key).count == 1  # counted once (P-8)
    assert events == ["otp", "locked"]  # reserved before the lock, and never consumed under it
