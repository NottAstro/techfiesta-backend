"""Owner decision of 17 December 2026, N-7: an Admin given a temporary password by the other is told."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.notifications import template_versions
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import Api, account, refused
from tests.notifications.template_helpers import save_version

pytestmark = pytest.mark.django_db
NOTICE = "temporary_password_notice"
STATEMENT_START = "SYSTEM SECURITY STATEMENT"
STATEMENT_END = "END OF SYSTEM STATEMENT"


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


HARMLESS_SUBJECT = "Weekly newsletter"
HARMLESS_BODY = "Hello,\n\nNothing to do. Routine maintenance ran on {{ happened_at }}.\n"


@pytest.mark.parametrize("reworded_after_the_issue", [False, True])
def test_rewording_the_template_cannot_hide_what_happened_or_who_did_it(
    reworded_after_the_issue, django_capture_on_commit_callbacks, mailoutbox
):
    """The attack: the issuing Admin rewords the notice to something harmless, then takes the other Admin's
    account. Rewording between the issue and the send (the worker renders later) must not work either."""
    issuer, target = account(role=Role.ADMIN), account(role=Role.ADMIN)

    def reword():
        save_version(NOTICE, HARMLESS_SUBJECT, HARMLESS_BODY, actor=issuer)

    with django_capture_on_commit_callbacks(execute=True):
        if not reworded_after_the_issue:
            reword()
        assert _issue(_client(issuer), target).status_code == 200
        if reworded_after_the_issue:
            reword()  # still before the on-commit send
    (sent,) = mailoutbox
    assert sent.to == [target.email]
    assert sent.subject == f"[Temporary password issued] {HARMLESS_SUBJECT}"
    statement, _, editable = sent.body.partition(STATEMENT_END)
    assert sent.body.startswith(STATEMENT_START) and "Routine maintenance" in editable
    for fact in (
        "A temporary password was issued for your Admin account",
        "Your earlier password no longer works",
        issuer.full_name,
        issuer.email,
        f"account number {issuer.pk}",
    ):
        assert fact in statement


def test_the_preview_shows_the_fixed_statement_an_edit_cannot_remove():
    shown = template_versions.preview(NOTICE, HARMLESS_SUBJECT, HARMLESS_BODY)
    assert shown["subject"] == f"[Temporary password issued] {HARMLESS_SUBJECT}"
    assert shown["body"].startswith(STATEMENT_START) and STATEMENT_END in shown["body"]
