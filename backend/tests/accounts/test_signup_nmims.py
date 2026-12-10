"""NMIMS signup, signup OTP verification and resend (Phase 2 Task 7), through the real endpoints.

FR-TEAM-3–7, FR-TEAM-17–19, NFR-SEC-9, NFR-PRIV-2 / TB-64, FR-API-29; AT-ACC-01–08, 16, 28.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounts import credentials, identifiers
from apps.accounts.models import Account, AccountState, EmailOtp, OtpPurpose
from apps.accounts.services.signup import CONSENT_NOTICE_VERSION
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import Api, account, campus, last_code, nmims_body, refused

pytestmark = pytest.mark.django_db
SIGNUP_URL, VERIFY_URL, RESEND_URL = "/api/auth/signup/nmims", "/api/auth/otp/verify", "/api/auth/otp/resend"


@pytest.fixture(autouse=True)
def _campus():
    campus()


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    """Run on-commit dispatch, so emails are delivered (Celery is eager in tests)."""

    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _signed_up(api: Api, sent, **overrides) -> dict:
    body = nmims_body(**overrides)
    response = sent(lambda: api.post(SIGNUP_URL, body))
    assert response.status_code == 201, response.content
    return body


# --- Signup (FR-TEAM-3, FR-TEAM-4, FR-TEAM-7) -------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-4", "AT-ACC-01", "FR-TEAM-3", "NFR-PRIV-2", scope="infrastructure")
def test_a_valid_nmims_signup_creates_a_pending_otp_account_and_emails_the_college_address(sent):
    api = Api()
    body = nmims_body()
    response = sent(lambda: api.post(SIGNUP_URL, body))
    assert response.status_code == 201
    assert response.json() == {"ok": True, "account": {"state": "PENDING_OTP", "email": body["email"]}}
    created = Account.objects.get(email=body["email"])
    assert (created.state, created.participant_type, created.role) == ("PENDING_OTP", "NMIMS", "PARTICIPANT")
    assert (created.sap_id, created.mobile, created.campus.name) == (
        body["sap"],
        "9876543210",
        "Test Campus North",
    )
    assert created.unique_user_id is None and created.check_password(body["password"])
    assert created.consent_at is not None and created.consent_version == CONSENT_NOTICE_VERSION  # TB-64
    assert mail.outbox[0].to == [body["email"]]  # the college address (FR-TEAM-4)
    assert EmailLog.objects.get().template == "signup_otp"
    actions = set(AuditLog.objects.filter(participant=created).values_list("action", flat=True))
    assert actions == {AuditAction.SIGNUP, AuditAction.OTP_ISSUED}


def test_a_pending_otp_account_cannot_use_anything_but_its_allowlist(sent):
    api = Api()
    body = _signed_up(api, sent)
    assert api.login(body["email"]).status_code == 200  # OD-12: it may sign in
    assert api.get("/api/auth/me").json()["account"]["state"] == "PENDING_OTP"  # FR-API-12
    refused(api.get("/api/admin/config"), 403, "ACCOUNT_NOT_ACTIVE")  # deny-by-default: registration included


@pytest.mark.srs("FR-TEAM-7", "AT-ACC-06")
def test_AT_ACC_06_signup_with_a_registered_email_is_refused_on_the_email_field(sent):
    api = Api()
    taken = _signed_up(api, sent)
    body = refused(api.post(SIGNUP_URL, nmims_body(email=taken["email"].upper())), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"email": "An account with this email already exists."}
    assert (body["field"], body["error"]) == ("email", "An account with this email already exists.")


@pytest.mark.srs("FR-TEAM-7", "AT-ACC-07")
def test_AT_ACC_07_signup_with_a_registered_sap_id_is_refused_on_the_sap_field(sent):
    api = Api()
    taken = _signed_up(api, sent)
    body = refused(api.post(SIGNUP_URL, nmims_body(sap=taken["sap"])), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"sap": "That SAP ID already has an account."} and body["field"] == "sap"


@pytest.mark.srs("FR-TEAM-3", "AT-ACC-08", "FR-API-29")
@pytest.mark.parametrize("sap", ["1234567", "1234567890123", "12345abc", "", "1234 5678"])
def test_AT_ACC_08_a_sap_id_that_is_not_8_to_12_digits_is_refused(sap):
    body = refused(Api().post(SIGNUP_URL, nmims_body(sap=sap)), 400, "VALIDATION_FAILED")
    assert "sap" in body["errors"]
    assert not Account.objects.exists()


@pytest.mark.srs("FR-TEAM-3", "FR-API-29", "NFR-SEC-6", scope="infrastructure")
@pytest.mark.parametrize(
    ("override", "field"),
    [
        ({"name": "A"}, "name"),
        ({"name": "  "}, "name"),
        ({"email": "not-an-email"}, "email"),
        ({"phone": "5876543210"}, "phone"),
        ({"phone": "98765"}, "phone"),
        ({"campus": "Somewhere Else"}, "campus"),
        ({"campus": "Other", "campusOther": ""}, "campusOther"),  # OD-14: "Other" needs the typed name
        ({"year": "6"}, "year"),
        ({"year": ""}, "year"),
        ({"password": "short"}, "password"),
        ({"consent": False}, "consent"),
        ({"consent": "true"}, "consent"),
        ({"consent": None}, "consent"),
    ],
)
def test_every_form_rule_is_enforced_by_the_server(override, field):
    body = refused(Api().post(SIGNUP_URL, nmims_body(**override)), 400, "VALIDATION_FAILED")
    assert field in body["errors"]
    assert not Account.objects.exists() and not EmailLog.objects.exists()


@pytest.mark.parametrize("phone", ["+91 98765 43210", "098765-43210", "98765 43210"])
def test_a_phone_number_in_a_common_format_is_normalised(phone, sent):
    body = _signed_up(Api(), sent, phone=phone)
    assert Account.objects.get(email=body["email"]).mobile == "9876543210"


def test_an_inactive_campus_is_refused():
    campus("Closed Campus").__class__.objects.filter(name="Closed Campus").update(is_active=False)
    body = refused(Api().post(SIGNUP_URL, nmims_body(campus="Closed Campus")), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"campus": "Choose your campus from the list."}


def test_signup_needs_the_csrf_token():
    body = refused(Api().post(SIGNUP_URL, nmims_body(), csrf=False), 403, "FORBIDDEN")
    assert body["field"] is None and body["error"] == body["message"]  # the auth shape (TB-38)
    assert not Account.objects.exists()


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_signups_are_limited_per_source_address(sent):
    PlatformSettings.objects.filter(pk=1).update(signups_per_ip=2)
    api = Api()
    _signed_up(api, sent)
    _signed_up(api, sent)
    response = api.post(SIGNUP_URL, nmims_body())
    refused(response, 429, "RATE_LIMITED")
    assert int(response["Retry-After"]) > 0
    assert Account.objects.count() == 2


# --- Verification (FR-TEAM-4, NFR-SEC-9, FR-TEAM-17) ------------------------------------------------------


@pytest.mark.srs("FR-TEAM-4", "FR-TEAM-17", "AT-ACC-02")
def test_AT_ACC_02_the_correct_otp_activates_the_account_and_issues_a_unique_user_id(sent):
    api = Api()
    body = _signed_up(api, sent)
    response = api.post(VERIFY_URL, {"email": body["email"], "otp": last_code()})
    assert response.status_code == 200, response.content
    created = Account.objects.get(email=body["email"])
    assert created.state == AccountState.ACTIVE
    assert identifiers.UID_PATTERN.fullmatch(created.unique_user_id)
    assert response.json() == {
        "ok": True,
        "account": {"state": "ACTIVE", "unique_user_id": created.unique_user_id},
    }
    assert AuditLog.objects.filter(participant=created, action=AuditAction.OTP_VERIFIED).count() == 1


@pytest.mark.srs("NFR-SEC-9", "AT-ACC-03")
def test_AT_ACC_03_an_expired_otp_is_refused_and_the_account_stays_pending(sent):
    api = Api()
    body = _signed_up(api, sent)
    EmailOtp.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    refused(api.post(VERIFY_URL, {"email": body["email"], "otp": last_code()}), 400, "OTP_EXPIRED")
    assert Account.objects.get(email=body["email"]).state == AccountState.PENDING_OTP


@pytest.mark.srs("NFR-SEC-9", "AT-ACC-04")
def test_AT_ACC_04_the_same_otp_reused_after_success_is_refused(sent):
    api = Api()
    body = _signed_up(api, sent)
    code = last_code()
    assert api.post(VERIFY_URL, {"email": body["email"], "otp": code}).status_code == 200
    refused(api.post(VERIFY_URL, {"email": body["email"], "otp": code}), 400, "OTP_INVALID")


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-5", "FR-TEAM-6", "AT-ACC-05")
def test_AT_ACC_05_otp_requested_repeatedly_is_rate_limited_after_the_threshold(sent):
    api = Api()
    body = _signed_up(api, sent)  # the signup itself is the first of 3 OTP requests (TB-54)
    # The visible limit counts resends by email, as for an unknown email (no state oracle): 3 answered 200,
    # the 4th refused. The per-account budget (signup + 2 resends = 3) applies silently: the 3rd sends none.
    for _ in range(3):
        assert sent(lambda: api.post(RESEND_URL, {"email": body["email"]})).status_code == 200
    response = api.post(RESEND_URL, {"email": body["email"]})
    refused(response, 429, "RATE_LIMITED")
    assert int(response["Retry-After"]) > 0
    assert len(mail.outbox) == 3


@pytest.mark.srs("FR-TEAM-15j", "AT-ACC-28")
def test_AT_ACC_28_a_reset_otp_offered_to_the_signup_verification_endpoint_is_a_purpose_mismatch():
    active = account()
    code, _ = credentials.issue_otp(active, OtpPurpose.PASSWORD_RESET)
    body = refused(Api().post(VERIFY_URL, {"email": active.email, "otp": code}), 400, "OTP_PURPOSE_MISMATCH")
    assert body["field"] == "otp"
    assert EmailOtp.objects.get().consumed_at is not None  # B-01: the mismatched code is burned


def test_a_wrong_code_or_an_unknown_email_gets_the_same_refusal(sent):
    api = Api()
    body = _signed_up(api, sent)
    wrong = "000000" if last_code() != "000000" else "111111"
    first = refused(api.post(VERIFY_URL, {"email": body["email"], "otp": wrong}), 400, "OTP_INVALID")
    second = refused(api.post(VERIFY_URL, {"email": "nobody@nmims.test", "otp": wrong}), 400, "OTP_INVALID")
    assert first == second


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-5", scope="infrastructure")
def test_repeated_wrong_codes_lock_verification_and_a_resend_does_not_unlock(sent):
    api = Api()
    body = _signed_up(api, sent)
    wrong = "000000" if last_code() != "000000" else "111111"
    for _ in range(5):
        refused(api.post(VERIFY_URL, {"email": body["email"], "otp": wrong}), 400, "OTP_INVALID")
    refused(api.post(VERIFY_URL, {"email": body["email"], "otp": last_code()}), 429, "RATE_LIMITED")
    sent(lambda: api.post(RESEND_URL, {"email": body["email"]}))
    refused(api.post(VERIFY_URL, {"email": body["email"], "otp": last_code()}), 429, "RATE_LIMITED")


def test_a_resend_answers_identically_for_any_email_and_supersedes_the_previous_code(sent):
    api = Api()
    body = _signed_up(api, sent)
    first = last_code()
    answers = [
        sent(lambda e=email: api.post(RESEND_URL, {"email": e})).json()
        for email in [body["email"], "nobody@nmims.test", account().email]
    ]
    assert answers[0] == answers[1] == answers[2]
    assert len(mail.outbox) == 2  # only the pending account got a new code
    if last_code() != first:
        refused(api.post(VERIFY_URL, {"email": body["email"], "otp": first}), 400, "OTP_INVALID")
    assert api.post(VERIFY_URL, {"email": body["email"], "otp": last_code()}).status_code == 200


# --- The Unique User ID (FR-TEAM-17–19, TB-53) --------------------------------------------------------------


@pytest.mark.srs("FR-TEAM-19", "AT-ACC-16", "FR-TEAM-17")
def test_AT_ACC_16_unique_user_ids_are_neither_sequential_nor_enumerable(sent):
    api = Api()
    ids = []
    for _ in range(6):
        body = _signed_up(api, sent)
        api.post(VERIFY_URL, {"email": body["email"], "otp": last_code()})
        ids.append(Account.objects.get(email=body["email"]).unique_user_id)
    # Uniqueness and the pattern, end to end through signup and verification. Non-enumerability itself is
    # proved by the `secrets.choice` source test and the seeded-RNG test below (no flaky statistical check).
    assert len(set(ids)) == 6 and all(identifiers.UID_PATTERN.fullmatch(uid) for uid in ids)


@pytest.mark.srs("FR-TEAM-19", "AT-ACC-16")
def test_AT_ACC_16_issued_ids_follow_the_rng_and_are_not_an_arithmetic_progression(monkeypatch):
    """Deterministic: with the RNG stubbed by a seeded generator, the IDs are exactly what it draws (so they
    carry no counter), and they are not an arithmetic progression."""
    import random

    rng = random.Random(20260)  # noqa: S311  (deterministic test double)
    monkeypatch.setattr(identifiers.secrets, "choice", rng.choice)
    ids = [identifiers.new_unique_user_id() for _ in range(8)]
    expected_rng = random.Random(20260)  # noqa: S311  (deterministic test double)
    assert ids == [
        identifiers.UID_PREFIX + "".join(expected_rng.choice(identifiers.CROCKFORD) for _ in range(8))
        for _ in range(8)
    ]
    assert len(set(ids)) == 8 and all(identifiers.UID_PATTERN.fullmatch(uid) for uid in ids)
    values = [int("".join(f"{identifiers.CROCKFORD.index(c):02d}" for c in uid[5:])) for uid in ids]
    steps = {b - a for a, b in zip(values, values[1:], strict=False)}
    assert len(steps) > 1


def test_the_unique_user_id_comes_from_the_secrets_module_and_never_changes(monkeypatch):
    pending = account(state=AccountState.PENDING_APPROVAL)  # before patching: Django's salts use secrets too
    drawn = []
    monkeypatch.setattr(identifiers.secrets, "choice", lambda alphabet: drawn.append(alphabet) or "7")
    assert identifiers.issue_unique_user_id(pending) == "TF26-77777777"
    assert drawn == [identifiers.CROCKFORD] * 8
    assert identifiers.issue_unique_user_id(pending) == "TF26-77777777"  # FR-TEAM-18: stable
