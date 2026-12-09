"""Stale approval and rejection emails (AUD-20; FR-TEAM-12, FR-TEAM-13, FR-CNT-14).

An approval or rejection email is rendered from the live account at send time, so the worker refuses it
(`FAILED` / `not-current`, no attempt, no send) unless no newer decision email exists for the account and the
account is still in the state the decision put it in.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.identifiers import new_unique_user_id
from apps.accounts.models import AccountState
from apps.notifications import service
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from tests.accounts.auth_api import account
from tests.db_guard import connect_guarded
from tests.notifications.test_stale_credential_emails import (
    INSERT_ACCOUNT,
    _only_on_a_throwaway_database,
    _params,
)

pytestmark = pytest.mark.django_db
CID = uuid.UUID(int=20)


def deliver(email_id: int):
    return service.deliver(email_id, now=timezone.now() + timedelta(seconds=1))


def _queue(target, template) -> EmailLog:
    with transaction.atomic():
        return queue_email(template, account=target, trigger="approval.test", correlation_id=CID)


def _set_state(target, state) -> None:
    target.state = state
    fields = ["state"]
    if state == AccountState.ACTIVE and not target.unique_user_id:
        # An active participant always holds a Unique User ID (accounts_account_active_participant_has_uid).
        target.unique_user_id = new_unique_user_id()
        fields.append("unique_user_id")
    target.save(update_fields=fields)


def _refused_as_not_current(row: EmailLog) -> None:
    assert deliver(row.pk) == EmailState.FAILED
    row.refresh_from_db()
    assert (row.state, row.last_error, row.attempts, row.sent_at) == (
        EmailState.FAILED,
        service.NOT_CURRENT,
        0,
        None,
    )
    assert mail.outbox == []
    assert deliver(row.pk) is None  # final


@pytest.mark.srs("FR-TEAM-12", "FR-TEAM-13", scope="infrastructure")
def test_a_current_approval_and_a_current_rejection_are_sent():
    approved = account(state=AccountState.ACTIVE)
    row = _queue(approved, Template.EXTERNAL_APPROVED)
    assert deliver(row.pk) == EmailState.SENT
    assert approved.unique_user_id in mail.outbox[-1].body

    rejected = account(state=AccountState.REJECTED)
    row = _queue(rejected, Template.EXTERNAL_REJECTED)
    assert deliver(row.pk) == EmailState.SENT
    assert len(mail.outbox) == 2


@pytest.mark.srs("FR-TEAM-13", scope="infrastructure")
def test_a_rejection_is_not_current_after_the_applicant_reapplies():
    target = account(state=AccountState.REJECTED)
    row = _queue(target, Template.EXTERNAL_REJECTED)
    _set_state(target, AccountState.PENDING_APPROVAL)  # reapplied before the worker sent it
    _refused_as_not_current(row)


@pytest.mark.srs("FR-TEAM-13", scope="infrastructure")
def test_an_older_decision_is_not_current_when_a_newer_decision_email_exists():
    target = account(state=AccountState.REJECTED)
    old = _queue(target, Template.EXTERNAL_REJECTED)
    _set_state(target, AccountState.ACTIVE)  # reapplied and approved
    new = _queue(target, Template.EXTERNAL_APPROVED)
    _refused_as_not_current(old)
    assert deliver(new.pk) == EmailState.SENT


@pytest.mark.srs("FR-TEAM-12", scope="infrastructure")
def test_a_newer_decision_email_makes_an_older_one_stale_even_if_the_state_matches():
    target = account(state=AccountState.ACTIVE)
    old = _queue(target, Template.EXTERNAL_APPROVED)
    _queue(target, Template.EXTERNAL_APPROVED)
    _refused_as_not_current(old)


@pytest.mark.srs("FR-TEAM-12", scope="infrastructure")
def test_an_approval_is_not_current_after_the_account_is_suspended():
    target = account(state=AccountState.ACTIVE)
    row = _queue(target, Template.EXTERNAL_APPROVED)
    _set_state(target, AccountState.SUSPENDED)
    _refused_as_not_current(row)


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_a_decision_email_for_an_account_locked_by_another_transaction_stays_pending():
    _only_on_a_throwaway_database()
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '10s'")
    observer = connect_guarded(**_params(), autocommit=True)
    holder = connect_guarded(**_params())
    for conn in (observer, holder):
        conn.execute("SET lock_timeout = '10s'")
    holder.commit()
    email = f"busy-decision-{uuid.uuid4().hex}@example.com"
    account_id = observer.execute(INSERT_ACCOUNT, [email]).fetchone()[0]
    email_id = observer.execute(
        "INSERT INTO notifications_emaillog (recipient, template, trigger, purpose, state, attempts,"
        " next_attempt_at, last_error, correlation_id, created_at, account_id)"
        " VALUES (%s, 'external_approved', 'probe', '', 'PENDING', 0, now(), '',"
        " %s, now(), %s) RETURNING id",
        [email, uuid.uuid4(), account_id],
    ).fetchone()[0]
    try:
        holder.execute("SELECT id FROM accounts_account WHERE id = %s FOR UPDATE", [account_id])
        assert deliver(email_id) is None
        row = observer.execute(
            "SELECT state, attempts, last_error FROM notifications_emaillog WHERE id = %s", [email_id]
        ).fetchone()
        assert row == ("PENDING", 0, "") and mail.outbox == []
    finally:
        holder.rollback()
        observer.execute("DELETE FROM notifications_emaillog WHERE id = %s", [email_id])
        observer.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])
        holder.close()
        observer.close()
