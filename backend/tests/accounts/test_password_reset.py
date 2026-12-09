"""Password reset (Phase 2 Task 9), through the real endpoints: request → verify → complete.

FR-TEAM-15a–15o, FR-RBAC-14k, NFR-SEC-9, OD-32 a, TB-46, I-2, SD-62; AT-ACC-21–34, 55.
"""

from __future__ import annotations

import json
import re
import time
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounts import credentials, throttles
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    EmailOtp,
    OtpPurpose,
    PasswordResetToken,
    Role,
    SecurityState,
)
from apps.accounts.services import password as password_service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.cache import UnavailableCache
from apps.festival.models import PlatformSettings
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
REQUEST, VERIFY, COMPLETE = (f"/api/auth/password/reset/{step}" for step in ("request", "verify", "complete"))
NEW = "a brand new password"


@pytest.fixture(autouse=True)
def no_floor(monkeypatch):
    """The 500 ms floor (TB-46) is measured in its own test; elsewhere it would only slow the suite."""
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _code() -> str:
    return re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)


def _token(api: Api, identifier: str, code: str) -> str:
    response = api.post(VERIFY, {"id": identifier, "otp": code})
    assert response.status_code == 200, response.content
    return response.json()["reset_token"]


def _complete(api: Api, token: str, new: str = NEW, confirm: str | None = None):
    return api.post(
        COMPLETE, {"reset_token": token, "new_password": new, "new_password_confirm": confirm or new}
    )


def _requested(api: Api, sent, identifier: str):
    return sent(lambda: api.post(REQUEST, {"id": identifier}))


# --- Request (FR-TEAM-15b, 15c, 15i, 15n; TB-46) ------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-15c", "AT-ACC-21", "FR-TEAM-15a", "FR-TEAM-15b")
def test_AT_ACC_21_the_otp_goes_to_the_registered_email_not_one_in_the_request(sent):
    person = account(sap="70055556666")
    response = sent(lambda: Api().post(REQUEST, {"id": person.sap_id, "email": "attacker@evil.test"}))
    assert response.status_code == 200
    assert [m.to for m in mail.outbox] == [[person.email]]
    assert EmailOtp.objects.get().purpose == OtpPurpose.PASSWORD_RESET


@pytest.mark.srs("FR-TEAM-15i", "AT-ACC-22")
def test_AT_ACC_22_an_unknown_identifier_gets_the_identical_response_and_the_same_floor_wait(
    sent, monkeypatch
):
    """Full evidence, deterministic: the view's `time` is replaced by a fake clock with a fixed elapsed time,
    so a registered and an unknown identifier are shown to return the identical (status, body) and to sleep
    exactly `floor - elapsed`; no wall-clock comparison can be flaky. That the floor is measured with
    `perf_counter` follows from the fake exposing only that clock and `sleep`."""
    from types import SimpleNamespace

    from apps.accounts import views

    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0.5)
    person = account()
    elapsed = 0.2
    results, sleeps = {}, {}
    for label, identifier in [("registered", person.email), ("unknown", "nobody@example.com")]:
        readings, slept = iter([100.0, 100.0 + elapsed]), []
        monkeypatch.setattr(
            views, "time", SimpleNamespace(perf_counter=lambda r=readings: next(r), sleep=slept.append)
        )
        response = _requested(Api(), sent, identifier)
        results[label] = (response.status_code, json.dumps(response.json(), sort_keys=True))
        sleeps[label] = slept
    assert results["registered"] == results["unknown"] and results["registered"][0] == 200
    assert sleeps["registered"] == [pytest.approx(0.5 - elapsed)]
    assert sleeps["unknown"] == [pytest.approx(0.5 - elapsed)]


@pytest.mark.srs("FR-TEAM-15i", "AT-ACC-22", scope="infrastructure")
def test_the_real_clock_floor_holds_for_a_registered_and_an_unknown_identifier(sent, monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0.5)  # the real floor
    person = account()
    for identifier in (person.email, "nobody@example.com"):
        started = time.perf_counter()
        _requested(Api(), sent, identifier)
        assert time.perf_counter() - started >= 0.5 - 0.05  # TB-46 floor, with clock tolerance


def test_the_floor_also_covers_refusals(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0.5)
    started = time.perf_counter()
    refused(Api().post(REQUEST, {}), 400, "VALIDATION_FAILED")
    assert time.perf_counter() - started >= 0.5


def test_the_floor_sleeps_for_what_remains_of_it_measured_with_perf_counter(monkeypatch):
    """Deterministic: the view's own clock and sleep are replaced, so the arithmetic is proven exactly."""
    from types import SimpleNamespace

    from apps.accounts import views

    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0.5)
    for elapsed, expected in [(0.2, 0.3), (0.0, 0.5), (0.5, None), (0.9, None)]:
        readings, slept = iter([100.0, 100.0 + elapsed]), []
        monkeypatch.setattr(
            views, "time", SimpleNamespace(perf_counter=lambda r=readings: next(r), sleep=slept.append)
        )
        refused(Api().post(REQUEST, {}), 400, "VALIDATION_FAILED")  # a refusal takes the floor too
        if expected is None:
            assert slept == []  # already slower than the floor: no extra wait
        else:
            assert slept == [pytest.approx(expected)]  # floor minus elapsed


@pytest.mark.srs("FR-TEAM-15n", "AT-ACC-31")
def test_AT_ACC_31_a_reset_for_a_suspended_account_is_refused_without_revealing_it(sent):
    suspended = account(state=AccountState.SUSPENDED)
    assert (
        _requested(Api(), sent, suspended.email).json()
        == _requested(Api(), sent, "nobody@example.com").json()
    )
    assert mail.outbox == [] and not EmailOtp.objects.exists()
    refused(Api().post(VERIFY, {"id": suspended.email, "otp": "123456"}), 400, "OTP_INVALID")


@pytest.mark.srs("FR-TEAM-15n", "AT-ACC-32")
def test_AT_ACC_32_a_reset_for_a_pending_otp_account_is_refused(sent):
    pending = account(state=AccountState.PENDING_OTP)
    assert _requested(Api(), sent, pending.email).status_code == 200
    assert mail.outbox == [] and not EmailOtp.objects.filter(purpose=OtpPurpose.PASSWORD_RESET).exists()


@pytest.mark.parametrize("state", [AccountState.PENDING_APPROVAL, AccountState.REJECTED])
def test_a_reset_for_an_unapproved_account_is_refused(state, sent):
    _requested(Api(), sent, account(state=state).email)
    assert mail.outbox == []


@pytest.mark.srs("FR-TEAM-15l", "AT-ACC-34")
@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")  # QR, redemption, top-up, uploads: later
def test_AT_ACC_34_reset_requests_are_rate_limited_per_account_and_per_address(sent):
    person = account(sap="70077778888")
    for identifier in [person.email, person.sap_id, person.unique_user_id]:  # one account, three keys
        assert _requested(Api(), sent, identifier).status_code == 200
    response = Api().post(REQUEST, {"id": person.email})
    refused(response, 429, "RATE_LIMITED")
    assert int(response["Retry-After"]) > 0
    unknown = [Api().post(REQUEST, {"id": "ghost@example.com"}).status_code for _ in range(4)]
    assert unknown == [200, 200, 200, 429]  # an unknown identifier is limited identically
    PlatformSettings.objects.filter(pk=1).update(reset_requests_per_ip=7)
    refused(
        Api().post(REQUEST, {"id": "someone.new@example.com"}), 429, "RATE_LIMITED"
    )  # over the address limit


def test_reset_requests_count_against_the_per_account_otp_limit_silently(sent):
    PlatformSettings.objects.filter(pk=1).update(otp_requests_per_window=1)
    person = account()
    first = _requested(Api(), sent, person.email)
    second = _requested(Api(), sent, person.email)
    assert first.json() == second.json() and len(mail.outbox) == 1  # IMP-19


# --- Verify (OD-32 a; NFR-SEC-9; FR-TEAM-15j, 15k; SD-62) ---------------------------------------------------


@pytest.mark.srs("FR-TEAM-15k", scope="infrastructure")  # OD-32 a
def test_verify_returns_a_short_lived_token_and_leaves_the_otp_live(sent):
    person = account()
    _requested(Api(), sent, person.email)
    response = Api().post(VERIFY, {"id": person.email, "otp": _code()})
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    body = response.json()
    assert set(body) == {"ok", "reset_token", "expires_at"} and len(body["reset_token"]) >= 40
    assert EmailOtp.objects.get().consumed_at is None  # consumed only at completion (OD-32 a)
    assert PasswordResetToken.objects.get().token_hash != body["reset_token"]


@pytest.mark.srs("FR-TEAM-15j", "AT-ACC-27")
def test_AT_ACC_27_a_signup_otp_offered_to_the_reset_endpoint_is_a_purpose_mismatch():
    pending = account(state=AccountState.PENDING_OTP)
    code, _ = credentials.issue_otp(pending, OtpPurpose.SIGNUP_VERIFICATION)
    body = refused(Api().post(VERIFY, {"id": pending.email, "otp": code}), 400, "OTP_PURPOSE_MISMATCH")
    assert body["field"] == "otp" and not PasswordResetToken.objects.exists()


def test_an_expired_reset_otp_is_refused(sent):
    person = account()
    _requested(Api(), sent, person.email)
    EmailOtp.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    refused(Api().post(VERIFY, {"id": person.email, "otp": _code()}), 400, "OTP_EXPIRED")


@pytest.mark.srs("FR-TEAM-15k", "FR-TEAM-15l", scope="infrastructure")
def test_reset_verification_locks_known_and_unknown_identifiers_alike(sent):
    person = account()
    _requested(Api(), sent, person.email)
    wrong = "000000" if _code() != "000000" else "111111"
    for identifier in [person.email, "nobody@example.com"]:
        statuses = [Api().post(VERIFY, {"id": identifier, "otp": wrong}).status_code for _ in range(6)]
        assert statuses == [400] * 5 + [429]
    refused(
        Api().post(VERIFY, {"id": person.email, "otp": _code()}), 429, "RATE_LIMITED"
    )  # locked: right too


# --- Complete (FR-TEAM-15d–15h; FR-DATA-27) -----------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-15d", "AT-ACC-23")
def test_AT_ACC_23_a_mismatched_confirmation_is_refused_on_that_field_and_consumes_nothing(sent):
    person = account()
    _requested(Api(), sent, person.email)
    code = _code()
    token = _token(Api(), person.email, code)
    body = refused(_complete(Api(), token, NEW, "something else"), 400, "PASSWORD_MISMATCH")
    assert body["errors"] == {"new_password_confirm": "The passwords do not match."}
    assert body["field"] == "new_password_confirm"
    assert EmailOtp.objects.get().consumed_at is None and PasswordResetToken.objects.get().consumed_at is None
    again = _token(Api(), person.email, code)  # the OTP can be reused (AT-ACC-23)
    assert _complete(Api(), again).status_code == 200


@pytest.mark.srs("FR-TEAM-15e")
def test_a_weak_new_password_is_refused_and_consumes_nothing(sent):
    person = account()
    _requested(Api(), sent, person.email)
    token = _token(Api(), person.email, _code())
    body = refused(_complete(Api(), token, "short", "short"), 400, "VALIDATION_FAILED")
    assert body["field"] == "new_password" and PasswordResetToken.objects.get().consumed_at is None


@pytest.mark.srs("FR-TEAM-15f", "FR-TEAM-15g", "AT-ACC-24", "NFR-SEC-2a")
@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")  # role change, revocation, suspension: Tasks 10-11
def test_AT_ACC_24_a_completed_reset_invalidates_every_session_and_does_not_sign_in(sent):
    person = account()
    signed_in = Api()
    signed_in.login(person.email)
    resetter = Api()
    _requested(resetter, sent, person.email)
    token = _token(resetter, person.email, _code())
    response = _complete(resetter, token)
    assert response.json() == {"ok": True, "message": "Password changed. Sign in with the new password."}
    refused(signed_in.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    refused(resetter.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")  # FR-TEAM-15g: not signed in
    assert not AccountSession.objects.filter(account=person).exists()


@pytest.mark.srs("FR-TEAM-15b", "AT-ACC-25", "AT-ACC-26", "FR-TEAM-15f")
def test_AT_ACC_25_26_the_new_password_signs_in_and_the_old_one_is_refused(sent):
    person = account()
    _requested(Api(), sent, person.email)
    _complete(Api(), _token(Api(), person.email, _code()))
    assert Api().login(person.email, NEW).status_code == 200
    refused(Api().login(person.email, PASSWORD), 401, "INVALID_CREDENTIALS")


@pytest.mark.srs("FR-TEAM-15k", "AT-ACC-29")
def test_AT_ACC_29_a_reset_otp_reused_after_a_successful_reset_is_refused(sent):
    person = account()
    _requested(Api(), sent, person.email)
    code = _code()
    _complete(Api(), _token(Api(), person.email, code))
    refused(Api().post(VERIFY, {"id": person.email, "otp": code}), 400, "OTP_INVALID")


@pytest.mark.srs("FR-DATA-27", "AT-ACC-30")
def test_AT_ACC_30_a_reset_token_reused_is_refused(sent):
    person = account()
    _requested(Api(), sent, person.email)
    token = _token(Api(), person.email, _code())
    assert _complete(Api(), token).status_code == 200
    body = refused(_complete(Api(), token, "yet another password"), 400, "RESET_TOKEN_INVALID")
    assert body["field"] == "reset_token"


def test_an_expired_or_unknown_reset_token_is_refused(sent):
    person = account()
    _requested(Api(), sent, person.email)
    token = _token(Api(), person.email, _code())
    PasswordResetToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    refused(_complete(Api(), token), 400, "RESET_TOKEN_EXPIRED")
    refused(_complete(Api(), "not-a-token"), 400, "RESET_TOKEN_INVALID")


def test_an_account_suspended_between_verify_and_complete_is_not_recovered(sent):
    person = account()
    _requested(Api(), sent, person.email)
    token = _token(Api(), person.email, _code())
    person.__class__.objects.filter(pk=person.pk).update(state=AccountState.SUSPENDED)
    refused(_complete(Api(), token), 400, "RESET_TOKEN_INVALID")  # IMP-26
    person.refresh_from_db()
    assert person.check_password(PASSWORD)


@pytest.mark.srs("FR-TEAM-15h", "AT-ACC-33")
def test_AT_ACC_33_a_successful_reset_sends_a_confirmation_stating_the_time(sent):
    person = account()
    _requested(Api(), sent, person.email)
    token = _token(Api(), person.email, _code())
    sent(lambda: _complete(Api(), token))
    confirmation = mail.outbox[-1]
    assert confirmation.to == [person.email] and "was changed on" in confirmation.body
    assert timezone.localtime().strftime("%d %b %Y") in confirmation.body


@pytest.mark.srs("FR-RBAC-14k", "FR-TEAM-15o", "AT-ACC-55")
def test_AT_ACC_55_staff_use_the_same_reset_flow_and_it_clears_a_forced_reset(sent):
    staff = account(role=Role.COIN_MANAGER, security=SecurityState.FORCE_PASSWORD_RESET)
    _requested(Api(), sent, staff.email)
    assert _complete(Api(), _token(Api(), staff.email, _code())).status_code == 200
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE  # OD-30 b: the reset is what clears it
    assert Api().login(staff.email, NEW).status_code == 200


# --- Audit (FR-TEAM-15m) and fail-closed --------------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-15m")
@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_every_request_verification_and_completed_change_is_audited_without_secrets(sent):
    person = account()
    _requested(Api(), sent, "nobody@example.com")
    _requested(Api(), sent, person.email)
    code = _code()
    Api().post(VERIFY, {"id": person.email, "otp": "000000" if code != "000000" else "111111"})
    token = _token(Api(), person.email, code)
    _complete(Api(), token)
    outcomes = [
        (entry.action, entry.metadata.get("outcome"))
        for entry in AuditLog.objects.filter(action__in=[AuditAction.RESET_REQUESTED, AuditAction.RESET_VERIFY_ATTEMPT])  # noqa: E501
        .order_by("created_at", "id")
    ]  # fmt: skip
    assert outcomes == [
        (AuditAction.RESET_REQUESTED, "no_account"),
        (AuditAction.RESET_REQUESTED, "otp_sent"),
        (AuditAction.RESET_VERIFY_ATTEMPT, "OTP_INVALID"),
        (AuditAction.RESET_VERIFY_ATTEMPT, "success"),
    ]
    changed = AuditLog.objects.get(action=AuditAction.PASSWORD_CHANGED)
    assert changed.metadata == {"mechanism": "reset"} and changed.source_address == "127.0.0.1"
    everything = json.dumps(list(AuditLog.objects.values()), default=str)
    for secret in [code, token, NEW, person.email]:
        assert secret not in everything


@pytest.mark.parametrize("url", [REQUEST, VERIFY])
def test_an_unavailable_rate_limit_store_refuses_the_reset_endpoints(url, monkeypatch):
    monkeypatch.setattr(throttles, "default_cache", UnavailableCache("", {}))
    refused(Api().post(url, {"id": account().email, "otp": "123456"}), 503, "SERVER_ERROR")


# --- C-10 / OD-36: the queue step re-checks eligibility under the account lock ---------------


@pytest.mark.srs("FR-TEAM-15n")
def test_a_suspension_between_the_eligibility_read_and_the_queue_step_queues_no_reset_otp(sent, monkeypatch):
    from apps.notifications.models import EmailLog

    person = account()
    real = password_service.reset_eligible
    calls = []

    def suspend_after_the_unlocked_read(candidate):
        result = real(candidate)
        if not calls:  # the unlocked read; an Admin's suspension then commits before the queue step
            Account.objects.filter(pk=person.pk).update(state=AccountState.SUSPENDED)
        calls.append(result)
        return result

    monkeypatch.setattr(password_service, "reset_eligible", suspend_after_the_unlocked_read)
    response = _requested(Api(), sent, person.email)
    assert calls == [True, False]  # re-checked on the locked row
    assert response.status_code == 200
    assert not EmailLog.objects.filter(template="reset_otp", account=person).exists() and mail.outbox == []
    outcomes = AuditLog.objects.filter(
        action=AuditAction.RESET_REQUESTED, target_type="account", target_id=str(person.pk)
    ).values_list("metadata__outcome", flat=True)
    assert list(outcomes) == ["not_eligible"]
    assert not AuditLog.objects.filter(action=AuditAction.OTP_ISSUED, target_id=str(person.pk)).exists()


def test_an_eligible_reset_request_queues_exactly_one_reset_otp(sent):
    from apps.notifications.models import EmailLog

    person = account()
    response = _requested(Api(), sent, person.email)
    assert response.status_code == 200
    assert EmailLog.objects.filter(template="reset_otp", account=person).count() == 1
    assert len(mail.outbox) == 1


@pytest.mark.srs("FR-TEAM-15n")
def test_the_reset_queueing_transaction_locks_the_account_row_for_update(sent):
    """C-10: the eligibility re-check runs on a row locked FOR UPDATE, before the email is queued."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    person = account()
    table = Account._meta.db_table
    with CaptureQueriesContext(connection) as queries:
        response = _requested(Api(), sent, person.email)
    assert response.status_code == 200
    statements = [q["sql"] for q in queries.captured_queries]
    locks = [
        i
        for i, sql in enumerate(statements)
        if sql.lstrip().upper().startswith("SELECT") and "FOR UPDATE" in sql.upper() and f'"{table}"' in sql
    ]
    assert locks, "no SELECT ... FOR UPDATE on the accounts table was issued"
    queued = [
        i
        for i, sql in enumerate(statements)
        if "INSERT INTO" in sql and "emaillog" in sql.lower().replace("_", "")
    ]
    assert queued and min(locks) < min(queued)  # locked before the email is queued
