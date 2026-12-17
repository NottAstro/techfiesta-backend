"""Email and SAP ID changes with OTP re-verification, through the real endpoints (Task 12; T12-B, T12-C).

AT-ACC-15, FR-TEAM-50, FR-TEAM-15j (purposes are not interchangeable), NFR-SEC-9 (single use, expiry,
lockout),
FR-TEAM-7 (email and SAP ID are unique), FR-TEAM-18 (the Unique User ID never changes), OD-28 (EMAIL_CHANGE
code to the new address, SAP_CHANGE code to the registered one; confirmed by the signed-in `otp/verify` with a
purpose), SD-62 (failures always count), SD-81 (the worker's currency rule), SD-87 (integrity mapping), P-4
(the current password), P-5 (what is addressed to the old email is retired), P-6 (supersession), P-8 (counting
before the uniqueness check), P-10 (the response).

Django renders `Now()` as `STATEMENT_TIMESTAMP()` on PostgreSQL, so inside a test's transaction a code minted
after a request is stamped later than the request's pending change, as in production.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from apps.accounts import throttles
from apps.accounts.models import (
    Account,
    AccountState,
    EmailOtp,
    OtpPurpose,
    PasswordResetToken,
    PendingProfileChange,
)
from apps.accounts.serializers import EMAIL_TAKEN, SAP_TAKEN
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival.service import current_settings
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.service import CANCELLED
from tests.accounts.auth_api import PASSWORD, Api, account, last_code, refused
from tests.accounts.profile_api import PROFILE, VERIFY, patch, signed_in, student

pytestmark = pytest.mark.django_db
NEW_EMAIL = "fresh.address@nmims.in"
NEW_SAP = "70099998888"
EMAIL_CHANGE, SAP_CHANGE = OtpPurpose.EMAIL_CHANGE, OtpPurpose.SAP_CHANGE


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def ask(api: Api, sent, **fields):
    """PATCH with the current password; the worker sends whatever was queued."""
    body = {"current": PASSWORD, **fields}
    return sent(lambda: patch(api, body))


def confirm(api: Api, purpose: str, code: str | None = None, **extra):
    return api.post(VERIFY, {"purpose": purpose, "otp": code or last_code(), **extra})


def live_pending(person: Account) -> list[PendingProfileChange]:
    return list(PendingProfileChange.objects.filter(account=person, consumed_at__isnull=True))


def audited(person: Account, action: AuditAction) -> list[AuditLog]:
    return list(
        AuditLog.objects.filter(target_type="account", target_id=str(person.pk), action=action).order_by("id")
    )


def _everything(row: AuditLog) -> str:
    """Every column of an audit row and its metadata JSON, as one string."""
    return json.dumps(row.metadata) + " ".join(
        str(getattr(row, c.name)) for c in AuditLog._meta.concrete_fields
    )


# --- AT-ACC-15 and the SAP ID counterpart ----------------------------------------------------------------


@pytest.mark.srs("AT-ACC-15", "FR-TEAM-50", "OD-28", "FR-TEAM-18", "FR-TEAM-7")
def test_AT_ACC_15_an_email_change_takes_effect_only_after_the_otp_sent_to_the_new_address(sent):
    person = student()
    old_email, uid = person.email, person.unique_user_id
    api, other_session = signed_in(person), signed_in(person)

    response = ask(api, sent, email=NEW_EMAIL.upper())  # stored lower-case, like signup
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["account"]["email"] == old_email  # nothing changes yet
    (entry,) = body["pending"]
    assert (entry["field"], entry["purpose"], entry["value"]) == ("email", "EMAIL_CHANGE", NEW_EMAIL)
    assert entry["expires_at"] is None  # the response precedes the worker: no code is minted yet
    assert [m.to for m in mail.outbox] == [[NEW_EMAIL]]  # the code goes to the NEW address (OD-28)
    assert Api().login(NEW_EMAIL).status_code == 401  # not usable before verification
    assert Api().login(old_email).status_code == 200

    response = confirm(api, EMAIL_CHANGE)
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["ok"] is True and result["pending"] == []
    assert result["account"]["email"] == NEW_EMAIL and result["account"]["unique_user_id"] == uid
    assert Account.objects.get(pk=person.pk).email == NEW_EMAIL
    assert Api().login(NEW_EMAIL).status_code == 200  # login uses the new email at once
    assert Api().login(old_email).status_code == 401
    assert api.get("/api/auth/me").status_code == 200  # sessions are kept
    assert other_session.get("/api/auth/me").status_code == 200
    assert not EmailOtp.objects.filter(account=person, consumed_at__isnull=True).exists()  # single use
    assert confirm(api, EMAIL_CHANGE, "000000").status_code == 400  # nothing pending any more


@pytest.mark.srs("AT-ACC-15", "FR-TEAM-50", "OD-28", "FR-AUD-1")
def test_the_email_change_is_audited_under_one_correlation_id_without_the_code_or_the_pending_value(sent):
    person = student()
    old_email = person.email
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    (issued,) = audited(person, AuditAction.OTP_ISSUED)
    (pending_row,) = live_pending(person)
    assert issued.metadata == {
        "purpose": "EMAIL_CHANGE",
        "profile_field": "email",
        "pending_change_id": pending_row.pk,
        "superseded_pending_change_ids": [],
    }
    assert NEW_EMAIL not in str(issued.metadata) and last_code() not in str(issued.metadata)
    pending = live_pending(person)[0]
    confirm(api, EMAIL_CHANGE)
    (verified,) = audited(person, AuditAction.OTP_VERIFIED)
    (changed,) = audited(person, AuditAction.PROFILE_CHANGED)
    assert verified.correlation_id == changed.correlation_id != issued.correlation_id
    assert changed.metadata == {"fields": ["email"], "pending_change_id": pending.pk}  # P-7: names only
    for row in (issued, verified, changed):  # no personal value, old or new, in any column (NFR-PRIV-3)
        assert old_email not in _everything(row) and NEW_EMAIL not in _everything(row)
    assert verified.metadata == {"purpose": "EMAIL_CHANGE", "pending_change_id": pending.pk}
    assert changed.actor_id == person.pk and changed.participant_id == person.pk
    pending.refresh_from_db()
    assert pending.consumed_at is not None


@pytest.mark.srs("AT-ACC-15", "FR-TEAM-50", "OD-28", "FR-TEAM-7")
def test_a_sap_id_change_sends_its_code_to_the_registered_address_and_applies_after_verification(sent):
    person = student()
    old_sap, old_email = person.sap_id, person.email
    api = signed_in(person)
    response = ask(api, sent, sap=NEW_SAP)
    assert response.status_code == 200, response.content
    assert [m.to for m in mail.outbox] == [[old_email]]  # the REGISTERED address, never one in the request
    (entry,) = response.json()["pending"]
    assert (entry["field"], entry["purpose"], entry["value"]) == ("sap", "SAP_CHANGE", NEW_SAP)
    assert entry["expires_at"] is None  # the response precedes the worker
    assert Account.objects.get(pk=person.pk).sap_id == old_sap
    result = confirm(api, SAP_CHANGE).json()
    assert result["account"]["sap"] == NEW_SAP and result["account"]["email"] == old_email
    assert Api().login(NEW_SAP).status_code == 200 and Api().login(old_sap).status_code == 401
    (changed,) = audited(person, AuditAction.PROFILE_CHANGED)
    assert changed.metadata["fields"] == ["sap"] and "changes" not in changed.metadata  # P-7: names only
    assert old_sap not in _everything(changed) and NEW_SAP not in _everything(changed)


@pytest.mark.srs("FR-TEAM-50", "OD-28", scope="infrastructure")
def test_a_request_may_carry_direct_fields_and_both_held_changes_each_confirmed_on_its_own(sent):
    person = student()
    api = signed_in(person)
    response = ask(api, sent, name="Asha V. Verma", email=NEW_EMAIL, sap=NEW_SAP)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["account"]["name"] == "Asha V. Verma"  # applied at once
    assert [(p["field"], p["purpose"]) for p in body["pending"]] == [
        ("email", "EMAIL_CHANGE"),
        ("sap", "SAP_CHANGE"),
    ]
    assert all(p["expires_at"] is None for p in body["pending"])  # not minted when the response is built
    assert sorted(m.to[0] for m in mail.outbox) == sorted([NEW_EMAIL, person.email])
    sap_code = next(m for m in mail.outbox if m.to == [person.email])
    email_code = next(m for m in mail.outbox if m.to == [NEW_EMAIL])
    code = lambda message: message.body.split("code is: ")[1][:6]  # noqa: E731
    assert confirm(api, SAP_CHANGE, code(sap_code)).status_code == 200  # SAP first
    result = confirm(api, EMAIL_CHANGE, code(email_code)).json()  # then the email, still pending
    assert (result["account"]["sap"], result["account"]["email"]) == (NEW_SAP, NEW_EMAIL)
    assert live_pending(person) == []


# --- Failures: the code (FR-TEAM-15j, NFR-SEC-9) ---------------------------------------------------------


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-50")
def test_a_wrong_code_is_refused_counted_and_locks_after_the_configured_failures(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    good = last_code()
    wrong = "000000" if good != "000000" else "111111"
    limit = current_settings().otp_max_failed_verifications
    for _ in range(limit):
        assert refused(confirm(api, EMAIL_CHANGE, wrong), 400, "OTP_INVALID")["errors"].keys() == {"otp"}
    refused(confirm(api, EMAIL_CHANGE, good), 429, "RATE_LIMITED")  # locked: even the right code waits
    assert Account.objects.get(pk=person.pk).email == person.email
    assert len(live_pending(person)) == 1


@pytest.mark.srs("NFR-SEC-9")
def test_an_expired_code_is_refused_and_the_change_stays_unapplied(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    code = last_code()
    EmailOtp.objects.filter(account=person).update(expires_at=timezone.now() - timedelta(seconds=1))
    refused(confirm(api, EMAIL_CHANGE, code), 400, "OTP_EXPIRED")
    assert Account.objects.get(pk=person.pk).email == person.email
    assert patch(api, {"name": "Asha V. Verma"}).json()["pending"] == []  # an expired change is inert (P-6)


@pytest.mark.srs("FR-TEAM-15j", "NFR-SEC-9")
def test_an_otp_of_another_purpose_never_confirms_a_change(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL, sap=NEW_SAP)
    email_code = next(m for m in mail.outbox if m.to == [NEW_EMAIL]).body.split("code is: ")[1][:6]
    response = refused(confirm(api, SAP_CHANGE, email_code), 400, "OTP_PURPOSE_MISMATCH")
    assert response["errors"].keys() == {"otp"}
    assert Account.objects.get(pk=person.pk).sap_id == person.sap_id


@pytest.mark.srs("FR-TEAM-15j", "NFR-SEC-9")
def test_a_signup_or_reset_code_cannot_confirm_a_profile_change(sent):
    from apps.accounts import credentials

    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    for purpose in (OtpPurpose.PASSWORD_RESET, OtpPurpose.SIGNUP_VERIFICATION):
        code, _ = credentials.issue_otp(person, purpose)
        refused(confirm(api, EMAIL_CHANGE, code), 400, "OTP_PURPOSE_MISMATCH")
    assert Account.objects.get(pk=person.pk).email == person.email


@pytest.mark.srs("NFR-SEC-9", "FR-DATA-26", "FR-TEAM-50")
def test_a_code_is_single_use_and_a_new_request_supersedes_the_earlier_one(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email="first.value@nmims.in")
    first_code = last_code()
    ask(api, sent, email=NEW_EMAIL)  # P-6: supersedes; the first code can no longer confirm
    (only,) = live_pending(person)
    assert only.new_value == NEW_EMAIL
    assert [m.to for m in mail.outbox][-1] == [NEW_EMAIL]
    if first_code != last_code():
        refused(confirm(api, EMAIL_CHANGE, first_code), 400, "OTP_INVALID")
    assert Account.objects.get(pk=person.pk).email == person.email
    assert confirm(api, EMAIL_CHANGE).status_code == 200
    assert Account.objects.get(pk=person.pk).email == NEW_EMAIL  # the later value, not the first
    refused(confirm(api, EMAIL_CHANGE), 400, "OTP_INVALID")  # single use


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-50", scope="infrastructure")
def test_a_code_minted_for_an_earlier_request_is_dropped_when_a_newer_request_supersedes_it(sent):
    """The earlier request's email was already sent (its code is live); the newer request must consume it."""
    person = student()
    api = signed_in(person)
    ask(api, sent, email="first.value@nmims.in")
    assert (
        EmailOtp.objects.filter(account=person, purpose=EMAIL_CHANGE, consumed_at__isnull=True).count() == 1
    )
    old = EmailOtp.objects.get(account=person, purpose=EMAIL_CHANGE)
    patch(api, {"current": PASSWORD, "email": NEW_EMAIL})  # queued, not yet sent
    old.refresh_from_db()
    assert old.consumed_at is not None
    assert not EmailOtp.objects.filter(
        account=person, purpose=EMAIL_CHANGE, consumed_at__isnull=True
    ).exists()


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-50", scope="infrastructure")
def test_an_otp_minted_before_its_pending_change_cannot_confirm_it(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    later = timezone.now() + timedelta(minutes=1)
    PendingProfileChange.objects.filter(account=person).update(created_at=later)  # the code is now the older
    refused(confirm(api, EMAIL_CHANGE), 400, "OTP_INVALID")
    assert Account.objects.get(pk=person.pk).email == person.email
    assert EmailOtp.objects.get(account=person).consumed_at is None  # nothing was spent by the refusal
    PendingProfileChange.objects.filter(account=person).update(
        created_at=timezone.now() - timedelta(minutes=1)
    )
    assert confirm(api, EMAIL_CHANGE).status_code == 200


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-50", scope="infrastructure")
def test_a_code_consumed_between_the_check_and_the_transaction_confirms_nothing(sent, monkeypatch):
    from apps.accounts import credentials

    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    original = credentials.check_otp

    def check_then_lose_the_race(*args, **kwargs):
        otp = original(*args, **kwargs)
        EmailOtp.objects.filter(pk=otp.pk).update(consumed_at=timezone.now())  # a concurrent confirmation
        return otp

    monkeypatch.setattr(credentials, "check_otp", check_then_lose_the_race)
    refused(confirm(api, EMAIL_CHANGE), 400, "OTP_INVALID")
    assert Account.objects.get(pk=person.pk).email == person.email
    assert audited(person, AuditAction.PROFILE_CHANGED) == []


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-50", scope="infrastructure")
def test_a_code_that_expires_between_the_check_and_the_transaction_confirms_nothing(sent, monkeypatch):
    from apps.accounts import credentials

    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    original = credentials.check_otp

    def check_then_expire(*args, **kwargs):
        otp = original(*args, **kwargs)
        EmailOtp.objects.filter(pk=otp.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        return otp

    monkeypatch.setattr(credentials, "check_otp", check_then_expire)
    refused(confirm(api, EMAIL_CHANGE), 400, "OTP_INVALID")
    assert Account.objects.get(pk=person.pk).email == person.email


# --- Who may confirm ---------------------------------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-50", "OD-28")
def test_confirming_needs_a_session_the_csrf_token_and_takes_no_email(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    code = last_code()
    refused(Api().post(VERIFY, {"purpose": "EMAIL_CHANGE", "otp": code}), 401, "AUTHENTICATION_REQUIRED")
    refused(api.post(VERIFY, {"purpose": "EMAIL_CHANGE", "otp": code}, csrf=False), 403, "FORBIDDEN")
    response = refused(
        confirm(api, EMAIL_CHANGE, code, email=NEW_EMAIL), 400, "VALIDATION_FAILED"
    )  # the account comes from the session
    assert response["errors"] == {"email": "This field is not accepted."}
    assert Account.objects.get(pk=person.pk).email == person.email
    assert confirm(api, EMAIL_CHANGE, code).status_code == 200


@pytest.mark.srs("FR-TEAM-50", "OD-28")
def test_another_accounts_session_cannot_confirm_this_accounts_change(sent):
    person, bystander = student(), student(sap="70055554444")
    ask(signed_in(person), sent, email=NEW_EMAIL)
    code = last_code()
    refused(confirm(signed_in(bystander), EMAIL_CHANGE, code), 400, "OTP_INVALID")
    assert Account.objects.get(pk=person.pk).email == person.email


@pytest.mark.srs("FR-TEAM-50", "OD-28")
def test_with_no_pending_change_the_answer_is_the_same_invalid_code_and_it_counts():
    person = student()
    api = signed_in(person)
    response = refused(confirm(api, EMAIL_CHANGE, "123456"), 400, "OTP_INVALID")
    assert response["errors"].keys() == {"otp"}
    refused(confirm(api, SAP_CHANGE, "123456"), 400, "OTP_INVALID")
    lockout = throttles.OtpLockout(person.pk, EMAIL_CHANGE)
    assert lockout._failures_key  # the failure was recorded under the (account, purpose) key
    assert cache.get(lockout._failures_key) == 1


@pytest.mark.srs("FR-TEAM-4", "FR-TEAM-15j", scope="infrastructure")
def test_the_anonymous_signup_verification_path_is_unchanged():
    refused(Api().post(VERIFY, {"otp": "123456"}), 400, "VALIDATION_FAILED")  # email still required
    refused(Api().post(VERIFY, {"email": "nobody@nmims.in", "otp": "123456"}), 400, "OTP_INVALID")
    refused(
        Api().post(VERIFY, {"purpose": "PASSWORD_RESET", "email": "a@b.test", "otp": "1"}),
        400,
        "VALIDATION_FAILED",
    )


# --- Requesting: current password, values, limits ----------------------------------------------------------


@pytest.mark.srs("FR-TEAM-50", "NFR-SEC-9")
def test_an_email_or_sap_change_needs_the_current_password(sent):
    person = student()
    api = signed_in(person)
    response = refused(sent(lambda: patch(api, {"email": NEW_EMAIL})), 400, "VALIDATION_FAILED")
    assert response["errors"] == {"current": "Enter your current password."}
    assert live_pending(person) == [] and mail.outbox == []


@pytest.mark.srs("NFR-SEC-9", "FR-RBAC-15", "FR-TEAM-50")
def test_a_wrong_current_password_is_refused_counted_audited_and_changes_nothing(sent):
    person = student()
    api = signed_in(person)
    body = {"current": "not the password", "email": NEW_EMAIL, "name": "Not Applied"}
    response = refused(sent(lambda: patch(api, body)), 401, "INVALID_CREDENTIALS")
    assert response["errors"] == {"current": "That isn't your current password."}
    assert Account.objects.get(pk=person.pk).full_name == "Asha Verma"  # the whole request is refused
    assert live_pending(person) == [] and mail.outbox == [] and not EmailLog.objects.exists()
    key = f"account:{person.pk}"
    assert throttles.AttemptLimiter(throttles.PASSWORD_CHANGE_FAILURES_PER_ACCOUNT).check(key).count == 1
    assert throttles.AttemptLimiter(throttles.CREDENTIAL_FAILURES_PER_ADDRESS).check("127.0.0.1").count == 1
    (failure,) = audited(person, AuditAction.LOGIN_FAILED)
    assert failure.metadata == {"outcome": "wrong_current_password", "context": "profile_change"}
    limit = current_settings().login_failures_per_account
    for _ in range(limit - 1):
        refused(patch(api, body), 401, "INVALID_CREDENTIALS")
    refused(patch(api, {**body, "current": PASSWORD}), 429, "RATE_LIMITED")  # locked, even for the right one
    assert live_pending(person) == []


@pytest.mark.srs("FR-TEAM-7", "FR-TEAM-50")
def test_a_taken_email_is_refused_with_the_existing_message_and_the_request_is_counted(sent):
    person, other = student(), student(sap="70055554444")
    other.email = f"taken{other.pk}@nmims.in"  # D1: the domain is judged before uniqueness
    other.save(update_fields=["email"])
    api = signed_in(person)
    for taken in (other.email, other.email.upper()):
        response = refused(
            sent(lambda taken=taken: patch(api, {"current": PASSWORD, "email": taken})),
            400,
            "VALIDATION_FAILED",
        )
        assert response["errors"] == {"email": EMAIL_TAKEN}
    assert live_pending(person) == [] and mail.outbox == []
    key = f"profile:{person.pk}"  # P-8: counted before the uniqueness check, under its own key
    assert throttles.AttemptLimiter(throttles.OTP_REQUESTS_PER_ACCOUNT).check(key).count == 2


@pytest.mark.srs("FR-TEAM-7", "FR-TEAM-50")
def test_a_taken_sap_id_is_refused_with_the_existing_message(sent):
    person, other = student(), student(sap="70055554444")
    response = refused(
        sent(lambda: patch(signed_in(person), {"current": PASSWORD, "sap": other.sap_id})),
        400,
        "VALIDATION_FAILED",
    )
    assert response["errors"] == {"sap": SAP_TAKEN}
    assert live_pending(person) == []


@pytest.mark.srs("FR-TEAM-50", "FR-TEAM-3", scope="infrastructure")
@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("email", "{email}", "That is already your email address."),
        ("email", "{EMAIL}", "That is already your email address."),
        ("sap", "{sap}", "That is already your SAP ID."),
    ],
)
def test_a_value_equal_to_the_current_one_is_refused(field, value, message):
    person = student()
    value = value.format(email=person.email, EMAIL=person.email.upper(), sap=person.sap_id)
    response = refused(
        patch(signed_in(person), {"current": PASSWORD, field: value}), 400, "VALIDATION_FAILED"
    )
    assert response["errors"] == {field: message}


@pytest.mark.srs("FR-TEAM-3", "FR-TEAM-50", scope="infrastructure")
@pytest.mark.parametrize(
    ("field", "value"),
    [("email", "not-an-email"), ("sap", "1234"), ("sap", "12345678901234"), ("sap", "70A1")],
)
def test_a_malformed_email_or_sap_id_is_refused(field, value):
    person = student()
    response = refused(
        patch(signed_in(person), {"current": PASSWORD, field: value}), 400, "VALIDATION_FAILED"
    )
    assert field in response["errors"]


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-50")
@pytest.mark.srs(
    "NFR-SEC-8", scope="infrastructure"
)  # one OTP-request limit; the other NFR-SEC-8 endpoints are Phase 4
def test_requests_for_a_change_are_limited_per_account(sent):
    person = student()
    api = signed_in(person)
    allowed = current_settings().otp_requests_per_window
    for n in range(allowed):
        assert ask(api, sent, email=f"value{n}@nmims.in").status_code == 200
    refused(ask(api, sent, email="one.too.many@nmims.in"), 429, "RATE_LIMITED")
    assert [p.new_value for p in live_pending(person)] == [f"value{allowed - 1}@nmims.in"]


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_the_request_is_atomic_a_refused_held_change_leaves_the_direct_fields_untouched(sent):
    person, other = student(), student(sap="70055554444")
    response = ask(signed_in(person), sent, name="Not Applied", email=other.email)
    refused(response, 400, "VALIDATION_FAILED")
    assert Account.objects.get(pk=person.pk).full_name == "Asha Verma"
    assert audited(person, AuditAction.PROFILE_CHANGED) == []


# --- The value is taken before confirmation (SD-87) ------------------------------------------------------


@pytest.mark.srs("FR-TEAM-7", "FR-TEAM-50")
def test_an_email_taken_after_the_request_is_refused_at_confirmation_and_the_change_retired(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    code = last_code()
    rival = account()
    Account.objects.filter(pk=rival.pk).update(email=NEW_EMAIL)  # someone else registered it meanwhile
    response = refused(confirm(api, EMAIL_CHANGE, code), 400, "VALIDATION_FAILED")
    assert response["errors"] == {"email": EMAIL_TAKEN}
    assert Account.objects.get(pk=person.pk).email == person.email
    assert live_pending(person) == []  # retired cleanly...
    retired = PendingProfileChange.objects.get(account=person)  # ...and kept as evidence, not deleted
    assert retired.consumed_at is not None and retired.new_value == NEW_EMAIL
    assert not EmailOtp.objects.filter(account=person, consumed_at__isnull=True).exists()
    assert audited(person, AuditAction.PROFILE_CHANGED) == []
    (verified,) = audited(person, AuditAction.OTP_VERIFIED)
    assert verified.metadata["outcome"] == "value_taken"
    assert verified.metadata["pending_change_id"] == retired.pk
    refused(confirm(api, EMAIL_CHANGE, code), 400, "OTP_INVALID")  # and the code is spent
    assert patch(api, {"current": PASSWORD, "email": "yet.another@nmims.in"}).status_code == 200  # may retry


@pytest.mark.srs("FR-TEAM-7", "FR-TEAM-50")
def test_a_sap_id_taken_after_the_request_is_refused_at_confirmation(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, sap=NEW_SAP)
    code = last_code()
    rival = student(sap="70055554444")
    Account.objects.filter(pk=rival.pk).update(sap_id=NEW_SAP)
    response = refused(confirm(api, SAP_CHANGE, code), 400, "VALIDATION_FAILED")
    assert response["errors"] == {"sap": SAP_TAKEN}
    assert Account.objects.get(pk=person.pk).sap_id == person.sap_id and live_pending(person) == []


# --- P-5: what names the old address is retired ----------------------------------------------------------


@pytest.mark.srs("FR-TEAM-50", "NFR-SEC-9")
def test_confirming_an_email_change_retires_the_reset_code_the_reset_token_and_queued_credential_emails(sent):
    person = student()
    api = signed_in(person)
    anonymous = Api()
    sent(lambda: anonymous.post("/api/auth/password/reset/request", {"id": person.email}))
    reset_code = last_code()
    token = anonymous.post("/api/auth/password/reset/verify", {"id": person.email, "otp": reset_code}).json()[
        "reset_token"
    ]
    assert PasswordResetToken.objects.filter(account=person, consumed_at__isnull=True).count() == 1
    ask(api, sent, email=NEW_EMAIL)  # delivered: its code is in the outbox
    email_code = last_code()
    # later requests are queued but not sent yet (no on-commit callbacks run)
    Api().post("/api/auth/password/reset/request", {"id": person.email})
    patch(api, {"current": PASSWORD, "sap": NEW_SAP})
    queued_reset = EmailLog.objects.get(account=person, template="reset_otp", state=EmailState.PENDING)
    queued_sap = EmailLog.objects.get(account=person, template="profile_otp", purpose=SAP_CHANGE)
    assert queued_sap.state == EmailState.PENDING
    assert confirm(api, EMAIL_CHANGE, email_code).status_code == 200

    for row in (queued_reset, queued_sap):
        row.refresh_from_db()
        assert (row.state, row.last_error, row.attempts) == (EmailState.FAILED, CANCELLED, 0)
    assert not PasswordResetToken.objects.filter(account=person, consumed_at__isnull=True).exists()
    assert not EmailOtp.objects.filter(account=person, consumed_at__isnull=True).exists()
    assert live_pending(person) == []  # the SAP change addressed to the old email is gone too
    retired_sap = PendingProfileChange.objects.get(account=person, field="SAP")
    assert retired_sap.consumed_at is not None  # kept as evidence
    (changed,) = audited(person, AuditAction.PROFILE_CHANGED)
    assert changed.metadata["retired_pending_change_ids"] == [retired_sap.pk]  # P-5, for the audit trail
    complete = Api().post(
        "/api/auth/password/reset/complete",
        {
            "reset_token": token,
            "new_password": "a brand new password",
            "new_password_confirm": "a brand new password",
        },
    )
    refused(complete, 400, "RESET_TOKEN_INVALID")
    assert Api().login(NEW_EMAIL).status_code == 200  # the password is unchanged


@pytest.mark.srs("FR-TEAM-15c", "FR-TEAM-50", scope="infrastructure")
def test_a_sap_change_confirmation_does_not_retire_unrelated_credentials(sent):
    person = student()
    api = signed_in(person)
    Api().post("/api/auth/password/reset/request", {"id": person.email})
    queued_reset = EmailLog.objects.get(account=person, template="reset_otp")
    ask(api, sent, sap=NEW_SAP)
    assert confirm(api, SAP_CHANGE).status_code == 200
    queued_reset.refresh_from_db()
    assert queued_reset.state == EmailState.PENDING  # the registered address did not change


@pytest.mark.srs("FR-TEAM-15c", "FR-TEAM-50", scope="infrastructure")
def test_after_an_email_change_a_reset_goes_to_the_new_address_only(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    confirm(api, EMAIL_CHANGE)
    mail.outbox.clear()
    sent(lambda: Api().post("/api/auth/password/reset/request", {"id": NEW_EMAIL}))
    assert [m.to for m in mail.outbox] == [[NEW_EMAIL]]
    mail.outbox.clear()
    sent(lambda: Api().post("/api/auth/password/reset/request", {"id": person.email}))
    assert mail.outbox == []  # the old address no longer names an account


@pytest.mark.srs("FR-TEAM-50", "NFR-SEC-2", scope="infrastructure")
def test_a_suspended_account_cannot_confirm(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email=NEW_EMAIL)
    code = last_code()
    Account.objects.filter(pk=person.pk).update(state=AccountState.SUSPENDED)
    refused(confirm(api, EMAIL_CHANGE, code), 403, "ACCOUNT_NOT_ACTIVE")
    assert Account.objects.get(pk=person.pk).email == person.email


# --- Review conditions (security L1; code S1-S4) ---------------------------------------------------------


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15l", scope="infrastructure")
def test_profile_requests_never_spend_the_password_reset_allowance(sent, monkeypatch):
    from apps.accounts.services import password as password_service

    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)
    person = student()
    api = signed_in(person)
    allowed = current_settings().otp_requests_per_window
    for n in range(allowed):
        assert ask(api, sent, email=f"value{n}@nmims.in").status_code == 200
    refused(ask(api, sent, email="one.too.many@nmims.in"), 429, "RATE_LIMITED")
    mail.outbox.clear()
    sent(lambda: Api().post("/api/auth/password/reset/request", {"id": person.email}))
    assert [m.to for m in mail.outbox] == [[person.email]]  # the reset still queued and sent its code
    assert EmailOtp.objects.get(account=person, purpose=OtpPurpose.PASSWORD_RESET)


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15l", scope="infrastructure")
def test_a_reset_request_does_not_spend_the_profile_allowance(sent, monkeypatch):
    from apps.accounts.services import password as password_service

    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)
    person = student()
    api = signed_in(person)
    for _ in range(current_settings().otp_requests_per_window):
        Api().post("/api/auth/password/reset/request", {"id": person.email})
    assert ask(api, sent, email=NEW_EMAIL).status_code == 200


@pytest.mark.srs("FR-TEAM-50", "OD-28", scope="infrastructure")
def test_a_pending_change_shows_a_null_expiry_while_its_email_is_queued_then_the_codes_expiry(sent):
    person = student()
    api = signed_in(person)
    queued = patch(api, {"current": PASSWORD, "email": NEW_EMAIL})  # queued: no callbacks run
    (entry,) = queued.json()["pending"]
    assert entry["expires_at"] is None and entry["value"] == NEW_EMAIL
    row = EmailLog.objects.get(account=person, template="profile_otp")
    assert row.state == EmailState.PENDING
    from apps.notifications import service

    assert service.deliver(row.pk, now=timezone.now() + timedelta(seconds=1)) == EmailState.SENT
    (entry,) = patch(api, {"name": "Asha V. Verma"}).json()["pending"]
    assert entry["expires_at"] == EmailOtp.objects.get(account=person).expires_at.isoformat()


@pytest.mark.srs("FR-TEAM-50", "NFR-SEC-2", scope="infrastructure")
def test_a_suspension_consumes_the_code_so_the_pending_change_is_hidden_even_after_reinstatement(sent):
    from apps.accounts.models import Role

    person = student()
    ask(signed_in(person), sent, email=NEW_EMAIL)
    admin = signed_in(account(role=Role.ADMIN))
    assert admin.post(f"/api/admin/accounts/{person.pk}/suspend", {"reason": "test"}).status_code == 200
    assert admin.post(f"/api/admin/accounts/{person.pk}/reinstate", {"reason": "test"}).status_code == 200
    response = patch(signed_in(person), {"name": "Asha V. Verma"})
    assert response.status_code == 200, response.content
    assert response.json()["pending"] == []  # inert: its code was consumed and its email cancelled


@pytest.mark.srs("FR-TEAM-50", "FR-CNT-14", scope="infrastructure")
@pytest.mark.parametrize("last_error", ["not-current", "cancelled", "SMTPException"])
def test_a_pending_change_whose_email_failed_is_hidden(last_error):
    person = student()
    api = signed_in(person)
    patch(api, {"current": PASSWORD, "email": NEW_EMAIL})  # queued
    EmailLog.objects.filter(account=person).update(state=EmailState.FAILED, last_error=last_error)
    assert patch(api, {"name": "Asha V. Verma"}).json()["pending"] == []


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
@pytest.mark.parametrize("body", ["5", "[{}]", '"text"', "null"])
def test_a_body_that_is_not_a_json_object_is_a_400_never_a_500(body):
    api = signed_in(student())
    response = api.client.patch(PROFILE, body, content_type="application/json", HTTP_X_CSRFTOKEN=api.token)
    refused(response, 400, "VALIDATION_FAILED")
    response = api.client.post(VERIFY, body, content_type="application/json", HTTP_X_CSRFTOKEN=api.token)
    refused(response, 400, "VALIDATION_FAILED")  # the verify path too (it falls to the anonymous serializer)


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
@pytest.mark.parametrize("data", [5, [{}], "text"])
def test_both_profile_serializers_refuse_a_non_object_without_raising(data):
    from types import SimpleNamespace

    from apps.accounts.serializers import ProfileOtpVerifySerializer, ProfileUpdateSerializer

    context = {"request": SimpleNamespace(user=student())}
    assert not ProfileUpdateSerializer(data=data, context=context).is_valid()
    assert not ProfileOtpVerifySerializer(data=data, context=context).is_valid()


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_the_current_password_alone_is_refused_it_only_authorises_an_email_or_sap_change():
    person = student()
    response = refused(
        patch(signed_in(person), {"current": PASSWORD, "name": "Asha V. Verma"}), 400, "VALIDATION_FAILED"
    )
    assert response["errors"] == {"current": "This field is not accepted."}
    assert Account.objects.get(pk=person.pk).full_name == "Asha Verma"


@pytest.mark.srs("FR-TEAM-50", scope="infrastructure")
def test_superseded_and_retired_pending_changes_are_kept_and_cited_by_the_audit_records(sent):
    person = student()
    api = signed_in(person)
    ask(api, sent, email="first.value@nmims.in")
    (first,) = live_pending(person)
    ask(api, sent, email=NEW_EMAIL)
    first.refresh_from_db()
    assert first.consumed_at is not None  # retired, not deleted
    (second,) = live_pending(person)
    assert PendingProfileChange.objects.filter(account=person).count() == 2
    last_issue = audited(person, AuditAction.OTP_ISSUED)[-1]
    assert last_issue.metadata["pending_change_id"] == second.pk
    assert last_issue.metadata["superseded_pending_change_ids"] == [first.pk]
    assert NEW_EMAIL not in str(last_issue.metadata)


# --- The service re-checks state under the account lock, with the gate out of the way -------------------


@pytest.mark.srs("FR-TEAM-50", "NFR-SEC-2", scope="infrastructure")
@pytest.mark.parametrize(
    ("update", "held", "code"),
    [
        ({"state": AccountState.SUSPENDED}, False, "ACCOUNT_NOT_ACTIVE"),
        ({"state": AccountState.SUSPENDED}, True, "ACCOUNT_NOT_ACTIVE"),
        ({"security_state": "FORCE_PASSWORD_RESET"}, False, "PASSWORD_CHANGE_REQUIRED"),
        ({"security_state": "MUST_CHANGE_PASSWORD"}, True, "PASSWORD_CHANGE_REQUIRED"),
        ({"state": AccountState.PENDING_APPROVAL}, True, "APPROVAL_PENDING"),
        ({"state": AccountState.REJECTED}, True, "APPROVAL_REJECTED"),
        ({"state": AccountState.PENDING_OTP}, True, "ACCOUNT_NOT_ACTIVE"),
    ],
)
def test_update_profile_rechecks_the_state_under_the_lock(update, held, code):
    from apps.accounts.services import profile
    from apps.core.errors import ApiError

    person = student()
    Account.objects.filter(pk=person.pk).update(**update)
    stale = Account.objects.get(pk=person.pk)
    stale.state, stale.security_state = AccountState.ACTIVE, "NONE"  # what a gate that ran earlier saw
    data = {"name": "Asha V. Verma"}
    if held:
        data |= {"email": NEW_EMAIL, "current": PASSWORD}
    with pytest.raises(ApiError) as caught:
        profile.update_profile(stale, data, source_address=None)
    assert str(caught.value.code) == code and caught.value.status == 403
    assert Account.objects.get(pk=person.pk).full_name == "Asha Verma" and live_pending(person) == []


@pytest.mark.srs("FR-TEAM-50", "NFR-SEC-2", scope="infrastructure")
@pytest.mark.parametrize(
    "update",
    [
        {"state": AccountState.SUSPENDED},
        {"state": AccountState.PENDING_APPROVAL},
        {"security_state": "FORCE_PASSWORD_RESET"},
    ],
)
def test_confirm_change_rechecks_active_and_no_security_state_under_the_lock(sent, update):
    from apps.accounts.services import profile
    from apps.core.errors import ApiError

    person = student()
    ask(signed_in(person), sent, email=NEW_EMAIL)
    code = last_code()
    Account.objects.filter(pk=person.pk).update(**update)
    with pytest.raises(ApiError) as caught:
        profile.confirm_change(Account.objects.get(pk=person.pk), EMAIL_CHANGE, code, source_address=None)
    assert str(caught.value.code) == "OTP_INVALID"
    assert Account.objects.get(pk=person.pk).email == person.email
    assert len(live_pending(person)) == 1  # nothing was spent or applied
