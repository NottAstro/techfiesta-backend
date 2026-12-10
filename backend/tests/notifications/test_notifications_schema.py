"""The email log (FR-CNT-14; TB-12, TB-65 narrowed): every email recorded, no body stored."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from apps.notifications.models import EmailLog, EmailState

pytestmark = pytest.mark.django_db

CHECK_VIOLATION = "23514"


def _log(**fields) -> EmailLog:
    values = {
        "recipient": "someone@example.com",
        "template": "otp_signup",
        "trigger": "identity.signup",
        "correlation_id": uuid.uuid4(),
    }
    values.update(fields)
    return EmailLog.objects.create(**values)


def _sqlstate(write) -> str | None:
    try:
        with transaction.atomic():
            write()
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None)
    return None


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_an_email_is_recorded_with_recipient_template_trigger_time_and_outcome():
    entry = EmailLog.objects.get(pk=_log().pk)
    assert (entry.recipient, entry.template, entry.trigger) == (
        "someone@example.com",
        "otp_signup",
        "identity.signup",
    )
    assert entry.state == EmailState.PENDING and entry.attempts == 0
    assert entry.created_at is not None and entry.next_attempt_at is not None


def test_the_state_and_attempt_count_are_checked():
    assert _sqlstate(lambda: _log(state="DELIVERED")) == CHECK_VIOLATION
    assert _sqlstate(lambda: _log(attempts=-1)) == CHECK_VIOLATION


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_the_log_has_no_column_that_could_hold_a_message_body():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'notifications_emaillog'"
        )
        columns = {row[0] for row in cursor.fetchall()}
    assert columns == {
        "id",
        "recipient",
        "template",
        "trigger",
        "account_id",
        "purpose",
        "state",
        "attempts",
        "next_attempt_at",
        "last_error",
        "correlation_id",
        "created_at",
        "sent_at",
        # Deliberate change (4.7a plan §12.1, ET-14): the template version in effect at the last attempt.
        # Still no body or subject column.
        "template_version",
    }
