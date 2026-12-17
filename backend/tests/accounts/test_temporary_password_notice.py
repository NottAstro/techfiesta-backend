"""Owner decision of 17 December 2026, N-7: an Admin given a temporary password by the other is told."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import Api, account, refused

pytestmark = pytest.mark.django_db
NOTICE = "temporary_password_notice"


def _client(person) -> Api:
    api = Api()
    assert api.login(person.email).status_code == 200
    return api


def _issue(api: Api, target, mechanism: str = "TEMPORARY_PASSWORD"):
    return api.post(f"/api/admin/accounts/{target.pk}/credential-setup", {"mechanism": mechanism})


def test_the_affected_admin_is_emailed_and_the_email_carries_no_password(
    django_capture_on_commit_callbacks, mailoutbox
):
    issuer, target = account(role=Role.ADMIN), account(role=Role.ADMIN)
    with django_capture_on_commit_callbacks(execute=True):
        response = _issue(_client(issuer), target)
    assert response.status_code == 200
    row = EmailLog.objects.get(template=NOTICE)
    assert row.account_id == target.pk and row.recipient == target.email and row.purpose == str(issuer.pk)
    (sent,) = mailoutbox
    assert sent.to == [target.email] and issuer.full_name in sent.body
    assert response.json()["temporary_password"] not in sent.body + sent.subject


@pytest.mark.parametrize("role", [r for r in Role.values if r not in (Role.ADMIN, Role.PARTICIPANT)])
def test_a_temporary_password_for_any_other_staff_role_sends_no_notice(role):
    assert _issue(_client(account(role=Role.ADMIN)), account(role=role)).status_code == 200
    assert not EmailLog.objects.filter(template=NOTICE).exists()


def test_a_setup_link_for_an_admin_sends_no_notice():
    assert (
        _issue(_client(account(role=Role.ADMIN)), account(role=Role.ADMIN), "SETUP_LINK").status_code == 200
    )
    assert not EmailLog.objects.filter(template=NOTICE).exists()


@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.ADMIN])
def test_no_other_role_can_issue_one(role):
    refused(_issue(_client(account(role=role)), account(role=Role.ADMIN)), 403, "FORBIDDEN")
    assert not EmailLog.objects.filter(template=NOTICE).exists()
