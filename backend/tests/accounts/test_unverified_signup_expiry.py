"""Owner decision of 17 December 2026, N-5: a signup never verified expires after 7 days."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.conf import settings
from django.utils import timezone

from apps.accounts import retention, tasks
from apps.accounts.models import Account, AccountState, EmailOtp, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import Api, account, campus, nmims_body

pytestmark = pytest.mark.django_db


BODY = nmims_body()  # one person: the same email and SAP ID every time


def _signup(capture) -> Account:
    """A real signup through the endpoint, so what it writes is what the job meets."""
    campus()
    body = BODY
    with capture(execute=True):
        response = Api().post("/api/auth/signup/nmims", body)
    assert response.status_code == 201, response.content
    return Account.objects.get(email__iexact=body["email"])


def _age(person, days: float) -> None:
    Account.objects.filter(pk=person.pk).update(created_at=timezone.now() - timedelta(days=days))


def _pending(capture, *, days: float = 8) -> Account:
    person = _signup(capture)
    _age(person, days)
    return person


def test_the_window_is_seven_days_and_the_job_is_scheduled():
    assert settings.PENDING_SIGNUP_EXPIRY_DAYS == 7
    entry = settings.CELERY_BEAT_SCHEDULE["expire-unverified-signups"]
    assert entry["task"] == tasks.expire_unverified_signups.name


def test_an_old_unverified_signup_frees_its_email_and_sap_id_once(django_capture_on_commit_callbacks):
    person = _pending(django_capture_on_commit_callbacks)
    email, sap = person.email, person.sap_id
    session = Api()
    assert session.login(person.email, BODY["password"]).status_code == 200

    assert retention.expire_unverified_signups() == 1
    assert retention.expire_unverified_signups() == 0

    person.refresh_from_db()
    assert person.email == f"expired-{person.pk}@expired-signup.invalid"
    assert (person.sap_id, person.full_name, person.mobile) == (None, "", "")
    assert not person.has_usable_password()
    assert session.get("/api/auth/me").status_code == 401
    assert not EmailOtp.objects.filter(account=person, consumed_at__isnull=True).exists()
    assert not EmailLog.objects.filter(account=person, recipient=email).exists()
    row = AuditLog.objects.get(action=AuditAction.SIGNUP_EXPIRED)
    assert row.target_id == str(person.pk) and email not in str(row.metadata)
    again = _signup(django_capture_on_commit_callbacks)  # the same email and SAP ID
    assert again.pk != person.pk and (again.email, again.sap_id) == (email, sap)


def test_a_younger_signup_and_every_other_state_are_kept(django_capture_on_commit_callbacks):
    young = _pending(django_capture_on_commit_callbacks, days=6.9)
    others = [
        account(state=s) for s in (AccountState.ACTIVE, AccountState.PENDING_APPROVAL, AccountState.REJECTED)
    ]
    for person in others:
        _age(person, 30)
    assert retention.expire_unverified_signups() == 0
    young.refresh_from_db()
    assert young.email == BODY["email"]


def test_a_signup_something_else_refers_to_is_kept(django_capture_on_commit_callbacks):
    from tests.access.helpers import make_grant

    person = _pending(django_capture_on_commit_callbacks)
    make_grant(person, account(role=Role.ADMIN))  # stands for any dependent record
    assert retention.expire_unverified_signups() == 0
    person.refresh_from_db()
    assert person.sap_id == BODY["sap"]
