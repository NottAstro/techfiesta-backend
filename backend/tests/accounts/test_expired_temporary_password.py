"""Owner decision of 17 December 2026, N-3: an expired temporary password needs a fresh issuance
(FR-RBAC-14g). Neither the self-service reset nor the password change clears it."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import CredentialSetupToken, EmailOtp, OtpPurpose, Role, SecurityState
from apps.accounts.services import password as password_service
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import Api, account, refused

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def no_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)


def _issued(role: str = Role.VOLUNTEER):
    """A staff account with a temporary password, issued through the API: (admin client, staff, password)."""
    admin = Api()
    assert admin.login(account(role=Role.ADMIN).email).status_code == 200
    person = account(role=role)
    response = admin.post(
        f"/api/admin/accounts/{person.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    )
    return admin, person, response.json()["temporary_password"]


def _lapse(person) -> None:
    CredentialSetupToken.objects.filter(account=person).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )


def _request_reset(person, capture) -> int:
    with capture(execute=True):
        assert Api().post("/api/auth/password/reset/request", {"id": person.email}).status_code == 200
    return EmailLog.objects.filter(account=person, template="reset_otp").count()


def test_an_unexpired_temporary_password_still_allows_a_reset(django_capture_on_commit_callbacks):
    _, person, _ = _issued()
    assert _request_reset(person, django_capture_on_commit_callbacks) == 1


@pytest.mark.srs("FR-RBAC-14g", scope="infrastructure")
def test_an_expired_one_gets_no_reset_code_and_a_fresh_issuance_clears_it(django_capture_on_commit_callbacks):
    admin, person, old = _issued()
    _lapse(person)
    assert _request_reset(person, django_capture_on_commit_callbacks) == 0
    assert not EmailOtp.objects.filter(account=person, purpose=OtpPurpose.PASSWORD_RESET).exists()
    refused(Api().login(person.email, old), 401, "TEMPORARY_PASSWORD_EXPIRED")

    response = admin.post(
        f"/api/admin/accounts/{person.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    )
    assert Api().login(person.email, response.json()["temporary_password"]).status_code == 200
    assert _request_reset(person, django_capture_on_commit_callbacks) == 1


@pytest.mark.srs("FR-RBAC-14g", scope="infrastructure")
def test_a_session_opened_before_the_expiry_cannot_change_it_afterwards():
    _, person, temporary = _issued()
    session = Api()
    assert session.login(person.email, temporary).status_code == 200
    _lapse(person)
    response = session.post(
        "/api/auth/password/change", {"current": temporary, "next": "a brand new password"}
    )
    refused(response, 401, "TEMPORARY_PASSWORD_EXPIRED")
    person.refresh_from_db()
    assert person.security_state == SecurityState.MUST_CHANGE_PASSWORD


def test_a_password_the_user_chose_is_never_treated_as_lapsed(django_capture_on_commit_callbacks):
    _, person, temporary = _issued()
    session = Api()
    assert session.login(person.email, temporary).status_code == 200
    changed = session.post(
        "/api/auth/password/change", {"current": temporary, "next": "a brand new password"}
    )
    assert changed.status_code == 200
    _lapse(person)
    assert _request_reset(person, django_capture_on_commit_callbacks) == 1
