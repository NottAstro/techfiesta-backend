"""Signed-in pending accounts finish their own signup (OD-37, ED-01): per-state allowlist extras.

A `PENDING_OTP` session may reach `auth-otp-verify` and `auth-otp-resend`; a `REJECTED` one
`auth-signup-external` (reapplication). The SD-26 eight names are unchanged (pinned in
`tests/security/test_security_gate.py`), the security-state step still runs first, and each view binds the
request to the caller's OWN email: a mismatch is the state's own gate refusal (403), raised before any
limiter, service or file write (for verify and resend after the serializer; for external signup before it,
because that serializer checks the reapplication password), so it counts nothing, audits nothing, stores
nothing and does not depend on whether the other email exists. A successful signup verification ends the
calling session (I-11 precedent); the client signs in again. Requests go through the real endpoints with CSRF
enforced.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts import throttles
from apps.accounts.middleware import (
    ACCOUNT_STATE_ALLOWED_VIEWS,
    ACCOUNT_STATE_EXTRA_VIEWS,
    SECURITY_STATE_ALLOWED_VIEWS,
)
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    EmailOtp,
    OtpPurpose,
    SecurityState,
)
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account, campus, last_code, nmims_body, refused

pytestmark = pytest.mark.django_db
SIGNUP_NMIMS, SIGNUP_EXTERNAL = "/api/auth/signup/nmims", "/api/auth/signup/external"
VERIFY, RESEND = "/api/auth/otp/verify", "/api/auth/otp/resend"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
GATE = {
    AccountState.PENDING_OTP: ("ACCOUNT_NOT_ACTIVE", "This account is not active yet."),
    AccountState.PENDING_APPROVAL: ("APPROVAL_PENDING", "This account is awaiting approval."),
    AccountState.REJECTED: ("APPROVAL_REJECTED", "This account's application was not approved."),
}


@pytest.fixture(autouse=True)
def _env(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    campus()


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _external_form(email: str, password: str = PASSWORD) -> dict:
    return {
        "name": "Ravi Kumar",
        "email": email,
        "phone": "9123456780",
        "institution": "City Engineering College",
        "city": "Pune",
        "year": "3",
        "program": "B.E.",
        "password": password,
        "consent": "true",
        "id_document": SimpleUploadedFile("card.png", PNG, content_type="image/png"),
    }


def _post_external(api: Api, email: str, password: str = PASSWORD, **extra):
    return api.client.post(
        SIGNUP_EXTERNAL, _external_form(email, password), HTTP_X_CSRFTOKEN=api.token, **extra
    )


def _signed_in_nmims_pending(sent) -> tuple[Api, Account]:
    body = nmims_body()
    assert sent(lambda: Api().post(SIGNUP_NMIMS, body)).status_code == 201
    api = Api()
    assert api.login(body["email"]).status_code == 200  # a pending account may sign in (OD-12)
    return api, Account.objects.get(email=body["email"])


def _signed_in_external_pending(sent) -> tuple[Api, Account]:
    email = "ravi.pending@college.test"
    assert sent(lambda: _post_external(Api(), email)).status_code == 201
    api = Api()
    assert api.login(email).status_code == 200
    return api, Account.objects.get(email=email)


def _signed_in_rejected() -> tuple[Api, Account]:
    person = account(state=AccountState.REJECTED)
    api = Api()
    assert api.login(person.email).status_code == 200
    return api, person


def _signed_in_pending_approval() -> tuple[Api, Account]:
    person = account(state=AccountState.PENDING_APPROVAL)
    api = Api()
    assert api.login(person.email).status_code == 200
    return api, person


def _gate_refusal(response, state) -> dict:
    code, message = GATE[state]
    body = refused(response, 403, code)
    assert body["message"] == message
    return body


def _cache_snapshot(*, ignore: str = "\0") -> dict:
    """Everything the rate-limit and lock-out stores hold (the tests use the in-process cache)."""
    return dict(cache._cache)  # noqa: SLF001


def _audit_count() -> int:
    return AuditLog.objects.count()


# --- the map ----


@pytest.mark.srs("FR-RBAC-14p", scope="infrastructure")
def test_the_extras_are_exactly_the_approved_names_and_leave_the_sd_26_set_alone():
    assert ACCOUNT_STATE_EXTRA_VIEWS == {
        AccountState.PENDING_OTP: frozenset({"auth-otp-verify", "auth-otp-resend"}),
        AccountState.REJECTED: frozenset({"auth-signup-external"}),
    }  # PENDING_APPROVAL gets nothing; `auth-login` is on no list
    every_name = ACCOUNT_STATE_ALLOWED_VIEWS.union(*ACCOUNT_STATE_EXTRA_VIEWS.values())
    assert "auth-login" not in every_name
    assert not ACCOUNT_STATE_ALLOWED_VIEWS & set().union(*ACCOUNT_STATE_EXTRA_VIEWS.values())


# --- signed-in verification ----


@pytest.mark.srs("FR-TEAM-4", "OD-37", scope="infrastructure")
def test_a_signed_in_nmims_applicant_verifies_and_the_calling_session_ends(sent):
    api, person = _signed_in_nmims_pending(sent)
    assert api.session_key and AccountSession.objects.filter(account=person).exists()
    response = api.post(VERIFY, {"email": person.email, "otp": last_code()})
    assert response.status_code == 200, response.content
    assert response.json()["account"]["state"] == "ACTIVE"  # the body is unchanged
    assert Account.objects.get(pk=person.pk).state == AccountState.ACTIVE
    assert not AccountSession.objects.filter(account=person).exists()
    cookie = response.cookies.get(settings.SESSION_COOKIE_NAME)
    assert cookie is not None and cookie.value == ""  # the cookie is deleted
    refused(api.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    assert Api().login(person.email).status_code == 200  # the client signs in again


@pytest.mark.srs("FR-TEAM-8a", "OD-37", scope="infrastructure")
def test_a_signed_in_external_applicant_verifies_and_the_calling_session_ends(sent):
    api, person = _signed_in_external_pending(sent)
    assert AccountSession.objects.filter(account=person).exists()
    response = api.post(VERIFY, {"email": person.email, "otp": last_code()})
    assert response.status_code == 200, response.content
    assert Account.objects.get(pk=person.pk).state == AccountState.PENDING_APPROVAL
    assert not AccountSession.objects.filter(account=person).exists()
    cookie = response.cookies.get(settings.SESSION_COOKIE_NAME)
    assert cookie is not None and cookie.value == ""
    refused(api.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")


def test_the_email_is_compared_normalised(sent):
    api, person = _signed_in_nmims_pending(sent)
    response = api.post(VERIFY, {"email": f"  {person.email.upper()} ", "otp": last_code()})
    assert response.status_code == 200, response.content


@pytest.mark.parametrize("path", [VERIFY, RESEND])
def test_a_mismatched_email_is_one_identical_refusal_and_changes_nothing(path, sent):
    api, person = _signed_in_nmims_pending(sent)
    other_pending = account(state=AccountState.PENDING_OTP)  # an email that exists, and one that does not
    otp = EmailOtp.objects.create(
        account=other_pending,
        purpose=OtpPurpose.SIGNUP_VERIFICATION,
        code_hash="a" * 64,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    before_cache, before_audit = _cache_snapshot(), _audit_count()
    before_mail = len(mail.outbox)
    body = {"otp": "000000"} if path == VERIFY else {}
    answers = [
        _gate_refusal(sent(lambda e=email: api.post(path, {**body, "email": e})), AccountState.PENDING_OTP)
        for email in (other_pending.email, "nobody@nmims.test", other_pending.email.upper())
    ]
    assert answers[0] == answers[1] == answers[2]
    assert _cache_snapshot() == before_cache  # no limiter, no lock-out counter touched
    assert _audit_count() == before_audit
    assert len(mail.outbox) == before_mail
    after = EmailOtp.objects.get(pk=otp.pk)
    assert (after.attempt_count, after.last_failed_at, after.consumed_at) == (0, None, None)
    assert Account.objects.get(pk=person.pk).state == AccountState.PENDING_OTP
    assert AccountSession.objects.filter(account=person).exists()  # the refusal ends nothing


def test_a_profile_purpose_verify_from_a_pending_otp_session_is_refused_and_the_signup_code_survives(sent):
    api, person = _signed_in_nmims_pending(sent)
    code = last_code()
    before_cache, before_audit = _cache_snapshot(), _audit_count()
    for purpose in (OtpPurpose.EMAIL_CHANGE, OtpPurpose.SAP_CHANGE):
        _gate_refusal(api.post(VERIFY, {"purpose": purpose, "otp": code}), AccountState.PENDING_OTP)
    assert _cache_snapshot() == before_cache and _audit_count() == before_audit
    assert not EmailOtp.objects.filter(account=person, consumed_at__isnull=False).exists()  # not burned
    assert api.post(VERIFY, {"email": person.email, "otp": code}).status_code == 200  # still verifies


def test_an_anonymous_verify_and_resend_work_as_before(sent):
    body = nmims_body()
    assert sent(lambda: Api().post(SIGNUP_NMIMS, body)).status_code == 201
    api = Api()
    assert sent(lambda: api.post(RESEND, {"email": body["email"]})).status_code == 200
    assert api.post(VERIFY, {"email": body["email"], "otp": last_code()}).status_code == 200


# --- resend ----


def test_a_signed_in_applicant_resends_to_their_own_email_with_the_usual_answer(sent):
    api, person = _signed_in_nmims_pending(sent)
    count = len(mail.outbox)
    response = sent(lambda: api.post(RESEND, {"email": person.email}))
    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "message": "If this email is awaiting verification, a new code has been sent.",
    }
    assert len(mail.outbox) == count + 1
    assert mail.outbox[-1].to == [person.email]
    assert Api().post(RESEND, {"email": "nobody@nmims.test"}).json() == response.json()  # anonymous parity


def test_resend_429_parity_signed_in_and_anonymous(sent):
    api, person = _signed_in_nmims_pending(sent)
    limit = 0
    while api.post(RESEND, {"email": person.email}).status_code == 200:
        limit += 1
        assert limit < 50
    refused(api.post(RESEND, {"email": person.email}), 429, "RATE_LIMITED")
    refused(Api().post(RESEND, {"email": person.email}), 429, "RATE_LIMITED")  # the same counter


# --- reapplication ----


@pytest.mark.srs("FR-TEAM-8", "OD-12", "OD-37", scope="infrastructure")
def test_a_rejected_session_reapplies_with_the_right_password(sent):
    api, person = _signed_in_rejected()
    response = sent(lambda: _post_external(api, person.email))
    assert response.status_code == 201, response.content
    # The email was verified at the first application, so a reapplication goes to the Admin queue (OD-12 b).
    assert response.json() == {"ok": True, "account": {"state": "PENDING_APPROVAL", "email": person.email}}
    assert Account.objects.get(pk=person.pk).state == AccountState.PENDING_APPROVAL


def test_a_wrong_password_from_a_rejected_session_is_the_counted_audited_email_taken_error():
    api, person = _signed_in_rejected()
    answer = refused(_post_external(api, person.email, "wrong password"), 400, "VALIDATION_FAILED")
    assert answer["errors"] == {"email": "An account with this email already exists."}
    rows = AuditLog.objects.filter(
        action=AuditAction.LOGIN_FAILED, target_type="account", target_id=str(person.pk)
    )
    assert rows.get().metadata["channel"] == "reapplication"
    assert (
        throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ACCOUNT).check(f"account:{person.pk}").count
        == 1
    )
    assert (
        Account.objects.get(pk=person.pk).state == AccountState.REJECTED
    )  # a session never replaces the password


def test_a_mismatched_email_from_a_rejected_session_is_refused_and_stores_no_file(tmp_path):
    api, person = _signed_in_rejected()
    taken = account(state=AccountState.REJECTED)
    before_cache = _cache_snapshot()  # the binding runs before even the per-address signup counter (TB-54)
    before_audit = _audit_count()
    answers = [
        _gate_refusal(_post_external(api, email, "wrong password"), AccountState.REJECTED)  # never checked
        for email in (taken.email, "nobody@college.test")
    ]
    assert answers[0] == answers[1]
    assert _cache_snapshot() == before_cache
    assert _audit_count() == before_audit
    assert not (tmp_path / "private").exists() or not any((tmp_path / "private").rglob("*.*"))
    assert Account.objects.get(pk=taken.pk).state == AccountState.REJECTED


# --- cross-state refusals ----


@pytest.mark.parametrize("path", [VERIFY, RESEND])
def test_pending_approval_is_refused_on_verify_and_resend(path):
    api, person = _signed_in_pending_approval()
    _gate_refusal(api.post(path, {"email": person.email, "otp": "000000"}), AccountState.PENDING_APPROVAL)


def test_pending_approval_is_refused_on_external_signup():
    api, person = _signed_in_pending_approval()
    _gate_refusal(_post_external(api, person.email), AccountState.PENDING_APPROVAL)


def test_pending_otp_is_refused_on_external_signup(sent):
    api, person = _signed_in_nmims_pending(sent)
    _gate_refusal(_post_external(api, person.email), AccountState.PENDING_OTP)


@pytest.mark.parametrize("path", [VERIFY, RESEND])
def test_rejected_is_refused_on_verify_and_resend(path):
    api, person = _signed_in_rejected()
    _gate_refusal(api.post(path, {"email": person.email, "otp": "000000"}), AccountState.REJECTED)


@pytest.mark.parametrize("state", list(GATE))
def test_auth_login_is_refused_for_every_pending_state_while_signed_in(state):
    person = account(state=state)
    api = Api()
    assert api.login(person.email).status_code == 200
    _gate_refusal(api.login(person.email), state)


@pytest.mark.parametrize("security", [SecurityState.MUST_CHANGE_PASSWORD, SecurityState.FORCE_PASSWORD_RESET])
def test_restricted_security_states_still_reach_only_their_six_names(security):
    person = account(security=security)
    api = Api()
    assert api.login(person.email).status_code == 200
    for path in (VERIFY, RESEND, "/api/auth/login"):
        refused(api.post(path, {"email": person.email, "otp": "000000"}), 403, "PASSWORD_CHANGE_REQUIRED")
    refused(_post_external(api, person.email), 403, "PASSWORD_CHANGE_REQUIRED")
    assert len(SECURITY_STATE_ALLOWED_VIEWS) == 6


def test_a_pending_otp_account_in_a_restricted_security_state_is_refused_first():
    person = account(state=AccountState.PENDING_OTP, security=SecurityState.MUST_CHANGE_PASSWORD)
    api = Api()
    assert api.login(person.email).status_code == 200
    refused(api.post(VERIFY, {"email": person.email, "otp": "000000"}), 403, "PASSWORD_CHANGE_REQUIRED")


@pytest.mark.parametrize("path", [VERIFY, RESEND])
def test_a_missing_csrf_token_is_refused_for_a_signed_in_pending_account(path, sent):
    api, person = _signed_in_nmims_pending(sent)
    response = api.post(path, {"email": person.email, "otp": "000000"}, csrf=False)
    assert refused(response, 403, "FORBIDDEN")["message"] == "CSRF verification failed."
    assert Account.objects.get(pk=person.pk).state == AccountState.PENDING_OTP


def test_a_missing_email_on_reapplication_is_the_ordinary_validation_error_and_touches_nothing():
    api, person = _signed_in_rejected()
    before_audit = _audit_count()
    form = _external_form(person.email)
    del form["email"]
    answer = refused(
        api.client.post(SIGNUP_EXTERNAL, form, HTTP_X_CSRFTOKEN=api.token), 400, "VALIDATION_FAILED"
    )
    assert "email" in answer["errors"]
    assert _audit_count() == before_audit


def test_a_missing_csrf_token_is_refused_on_reapplication_from_a_rejected_session():
    api, person = _signed_in_rejected()
    before_audit = _audit_count()
    response = api.client.post(SIGNUP_EXTERNAL, _external_form(person.email))  # no X-CSRFToken header
    assert refused(response, 403, "FORBIDDEN")["message"] == "CSRF verification failed."
    assert Account.objects.get(pk=person.pk).state == AccountState.REJECTED
    assert _audit_count() == before_audit


@pytest.mark.parametrize("path", [VERIFY, RESEND])
def test_the_binding_compares_like_storage_not_casefolded_pending_otp(path, sent):
    api, person = _signed_in_nmims_pending(sent)
    Account.objects.filter(pk=person.pk).update(email="a@strasse.de")
    before_cache, before_audit = _cache_snapshot(), _audit_count()
    body = {"email": "a@stra\u00dfe.de", **({"otp": "000000"} if path == VERIFY else {})}
    _gate_refusal(api.post(path, body), AccountState.PENDING_OTP)  # casefold would have let it through
    assert _cache_snapshot() == before_cache and _audit_count() == before_audit


def test_the_binding_compares_like_storage_not_casefolded_rejected():
    api, person = _signed_in_rejected()
    Account.objects.filter(pk=person.pk).update(email="a@strasse.de")
    before_cache, before_audit = _cache_snapshot(), _audit_count()
    _gate_refusal(_post_external(api, "a@stra\u00dfe.de", "wrong password"), AccountState.REJECTED)
    assert _cache_snapshot() == before_cache and _audit_count() == before_audit


def test_a_signed_in_active_caller_verifying_another_account_keeps_their_own_session(sent):
    other = Account.objects.get(email=_signup_nmims_email(sent))
    caller = account()
    api = Api()
    assert api.login(caller.email).status_code == 200
    response = api.post(VERIFY, {"email": other.email, "otp": last_code()})
    assert response.status_code == 200, response.content
    assert Account.objects.get(pk=other.pk).state == AccountState.ACTIVE
    assert api.get("/api/auth/me").status_code == 200  # the caller's session is not ended
    assert AccountSession.objects.filter(account=caller).exists()


def _signup_nmims_email(sent) -> str:
    body = nmims_body()
    assert sent(lambda: Api().post(SIGNUP_NMIMS, body)).status_code == 201
    return body["email"]
