"""Reapplication password guesses are limited and audited like login (C-12 / OD-40; FR-RBAC-15; OD-12 b)."""

from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.accounts import throttles
from apps.accounts.models import AccountState
from apps.accounts.passwords import DUMMY_PASSWORD_HASH
from apps.accounts.services import approval
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.cache import UnavailableCache
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
SIGNUP_URL = "/api/auth/signup/external"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
TAKEN = {"email": "An account with this email already exists."}


@pytest.fixture(autouse=True)
def private_root(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")


def _submit(email: str, password: str = PASSWORD):
    api = Api()
    form = {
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
    return api.client.post(SIGNUP_URL, form, HTTP_X_CSRFTOKEN=api.token)


def _rejected():
    return account(state=AccountState.REJECTED)


def _failures(person):
    return AuditLog.objects.filter(
        action=AuditAction.LOGIN_FAILED, target_type="account", target_id=str(person.pk)
    )


@pytest.mark.srs("FR-RBAC-15")
def test_login_failures_and_reapplication_failures_share_one_account_limit():
    person = _rejected()
    for _ in range(3):
        refused(Api().login(person.email, "wrong password"), 401, "INVALID_CREDENTIALS")
    for _ in range(2):  # TB-54: 5 per account per window, across both entry points
        assert refused(_submit(person.email, "wrong password"), 400, "VALIDATION_FAILED")["errors"] == TAKEN
    response = _submit(person.email)  # the right password is refused inside the window
    refused(response, 429, "RATE_LIMITED")
    assert int(response["Retry-After"]) > 0
    refused(Api().login(person.email), 429, "RATE_LIMITED")  # and login sees the same counter
    person.refresh_from_db()
    assert person.state == AccountState.REJECTED


@pytest.mark.srs("FR-RBAC-15")
def test_a_wrong_reapplication_password_is_audited_with_its_channel():
    person = _rejected()
    refused(_submit(person.email, "wrong password"), 400, "VALIDATION_FAILED")
    row = _failures(person).get()
    assert row.metadata == {
        "channel": "reapplication",
        "identifier_kind": "email",
        "outcome": "invalid_credentials",
    }
    assert "wrong password" not in str(row.metadata)


@pytest.mark.srs("FR-RBAC-15")
def test_reapplication_failures_count_against_the_per_address_limit_too():
    person = _rejected()
    for _ in range(2):
        refused(_submit(person.email, "wrong password"), 400, "VALIDATION_FAILED")
    counted = throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ADDRESS).check("127.0.0.1")
    assert counted.count == 2


@pytest.mark.srs("FR-RBAC-15")
@pytest.mark.parametrize("state", [AccountState.ACTIVE, AccountState.PENDING_APPROVAL])
def test_a_taken_email_that_cannot_reapply_still_runs_a_dummy_hash_check(state, monkeypatch):
    person = account(state=state)
    seen = []
    monkeypatch.setattr(approval, "check_password", lambda password, hashed: seen.append(hashed) or False)
    refused(_submit(person.email), 400, "VALIDATION_FAILED")
    assert seen == [DUMMY_PASSWORD_HASH]
    assert _failures(person).get().metadata["channel"] == "reapplication"  # counted and audited alike


@pytest.mark.srs("FR-RBAC-15")
def test_a_reapplication_and_a_brand_new_email_run_no_dummy_check_and_both_succeed(monkeypatch):
    person = _rejected()
    seen = []
    monkeypatch.setattr(approval, "check_password", lambda *args: seen.append(args) or False)
    assert _submit(person.email).status_code == 201  # the correct password reapplies
    assert _submit("brand.new@example.com").status_code == 201
    assert seen == []


@pytest.mark.srs("FR-RBAC-15")
def test_an_unavailable_rate_limit_store_refuses_a_reapplication_with_503(monkeypatch):
    person = _rejected()
    monkeypatch.setattr(throttles, "default_cache", UnavailableCache("", {}))
    refused(_submit(person.email), 503, "SERVER_ERROR")
    person.refresh_from_db()
    assert person.state == AccountState.REJECTED


def _exhaust_address_limit() -> None:
    limiter = throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ADDRESS)
    while limiter.check("127.0.0.1").allowed:
        limiter.hit("127.0.0.1")


@pytest.mark.srs("FR-RBAC-15")
def test_a_brand_new_email_signs_up_while_the_address_login_failure_limit_is_exhausted():
    taken = account(state=AccountState.ACTIVE)
    _exhaust_address_limit()
    assert _submit("fresh.applicant@example.com").status_code == 201  # campus NAT must not block a new email
    refused(_submit(taken.email), 429, "RATE_LIMITED")  # a taken email is still limited per address


@pytest.mark.srs("FR-RBAC-15")
def test_the_per_address_limit_is_enforced_on_the_taken_email_path():
    person = _rejected()
    _exhaust_address_limit()
    refused(_submit(person.email), 429, "RATE_LIMITED")  # even with the right password
    person.refresh_from_db()
    assert person.state == AccountState.REJECTED


@pytest.mark.srs("FR-RBAC-15")
def test_active_and_rejected_taken_emails_are_counted_alike_per_account():
    """C-12a: a refused signup for an ACTIVE account counts once, exactly as for a REJECTED one."""
    active, rejected = account(state=AccountState.ACTIVE), _rejected()
    refused(_submit(active.email, "wrong password"), 400, "VALIDATION_FAILED")
    refused(_submit(rejected.email, "wrong password"), 400, "VALIDATION_FAILED")
    limiter = throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ACCOUNT)
    assert limiter.check(f"account:{active.pk}").count == 1
    assert limiter.check(f"account:{rejected.pk}").count == 1
