# ruff: noqa: E501, S101  (test assertions)
"""The participant's email preferences and AT-CNT-06 (4.7b1 plan 5.6; AN-15; B-3; FR-CNT-16; TB-13, TB-40).

AT-CNT-06 is Partial at 4.7b1: the sign-up code, the reset code and the password-changed notice are proven
here; the QR and payment-confirmation emails do not exist until 4.6b1, so the AT is re-run there. The structural
guard (`tests/content/test_announcement_guards.py`) already covers them."""

from __future__ import annotations

import pytest
from django.core import mail

from apps.accounts.models import AccountState, OtpPurpose
from apps.audit.models import AuditLog
from apps.content import fanout
from apps.content.models import AnnouncementDispatch
from apps.notifications.models import EmailLog, NotificationPreference
from apps.notifications.templates import Template
from tests.content.announcement_helpers import (
    PREFERENCES_URL,
    client_for,
    make_account,
    make_announcement,
    make_participant,
    refused,
    send,
)
from tests.notifications.template_helpers import deliver, person, queue

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

ALWAYS = "Emails about your account, sign-in codes, registrations and payments are always sent."


@pytest.mark.srs("FR-CNT-16")
def test_the_default_is_to_receive_and_the_get_says_what_is_always_sent():
    """B-3. Mutation caught: a default of off (emergency notices would not reach people)."""
    client = client_for(make_account("PARTICIPANT"))
    response = client.get(PREFERENCES_URL)
    assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
    assert response.json() == {"ok": True, "preferences": {"announcement_email": True}, "always_sent": ALWAYS}
    assert NotificationPreference.objects.count() == 0  # reading writes nothing


@pytest.mark.srs("FR-CNT-16")
def test_turning_email_off_and_on_is_idempotent_by_value_and_audited_once_per_change():
    me = make_account("PARTICIPANT")
    client = client_for(me)
    same = send(client, "PUT", PREFERENCES_URL, {"announcement_email": True})
    assert same.status_code == 200 and same.json()["cancelled_pending"] == 0
    assert (
        NotificationPreference.objects.count() == 0
        and not AuditLog.objects.filter(action="notifications.preference_changed").exists()
    )
    off = send(client, "PUT", PREFERENCES_URL, {"announcement_email": False})
    assert off.status_code == 200 and off.json()["preferences"] == {"announcement_email": False}
    assert NotificationPreference.objects.get(account=me).announcement_email is False
    again = send(client, "PUT", PREFERENCES_URL, {"announcement_email": False})
    assert again.status_code == 200 and again.json()["cancelled_pending"] == 0
    entry = AuditLog.objects.get(action="notifications.preference_changed")
    assert entry.metadata == {"announcement_email_before": True, "announcement_email_after": False}
    assert entry.participant_id == me.pk and entry.target_type == "notification_preference"
    assert entry.target_id == me.unique_user_id and entry.actor_role == "PARTICIPANT"
    on = send(client, "PUT", PREFERENCES_URL, {"announcement_email": True})
    assert on.json()["preferences"] == {"announcement_email": True}
    assert client.get(PREFERENCES_URL).json()["preferences"] == {"announcement_email": True}
    assert AuditLog.objects.filter(action="notifications.preference_changed").count() == 2


@pytest.mark.srs("FR-CNT-16")
def test_the_body_is_strict():
    client = client_for(make_account("PARTICIPANT"))
    for body in (
        {},
        {"announcement_email": "false"},
        {"announcement_email": 0},
        {"announcement_email": None},
    ):
        refused(send(client, "PUT", PREFERENCES_URL, body))
    refused(send(client, "PUT", PREFERENCES_URL, {"announcement_email": True, "marketing": True}))
    assert NotificationPreference.objects.count() == 0


@pytest.mark.srs("FR-CNT-16")
def test_turning_email_off_cancels_the_callers_own_pending_announcement_emails_only():
    """AN-15. Mutation caught: another person's rows cancelled, or the caller's left to send."""
    me, other = make_participant(), make_participant()
    make_announcement(email=True)
    fanout.run()
    assert EmailLog.objects.filter(template="announcement", state="PENDING").count() == 2
    client = client_for(me)
    off = send(client, "PUT", PREFERENCES_URL, {"announcement_email": False})
    assert off.json()["cancelled_pending"] == 1
    mine = EmailLog.objects.get(template="announcement", account=me)
    assert (mine.state, mine.last_error, mine.attempts) == ("FAILED", "cancelled", 0)
    assert EmailLog.objects.get(template="announcement", account=other).state == "PENDING"


@pytest.mark.srs("AT-CNT-06", "FR-CNT-16")
def test_at_cnt_06_the_preference_never_touches_a_transactional_email_but_suppresses_an_announcement():
    """AT-CNT-06 (the sign-up code, the reset code, the password-changed notice; the QR and payment emails
    arrive with 4.6b1). Mutation caught: any transactional template reading the preference."""
    signup = person(state=AccountState.PENDING_OTP)
    reset = person()
    changed = person()
    for account in (signup, reset, changed):
        NotificationPreference.objects.create(account=account, announcement_email=False)
    rows = [
        queue(signup, Template.SIGNUP_OTP, purpose=OtpPurpose.SIGNUP_VERIFICATION),
        queue(reset, Template.RESET_OTP, purpose=OtpPurpose.PASSWORD_RESET),
        queue(changed, Template.PASSWORD_CHANGED),
    ]
    for row in rows:
        assert deliver(row.pk) == "SENT"
    assert len(mail.outbox) == 3
    # An announcement for the same people is suppressed.
    for index, account in enumerate((signup, reset, changed)):
        type(account).objects.filter(pk=account.pk).update(
            state=AccountState.ACTIVE, unique_user_id=f"TF26-C{index:07d}"
        )
    make_announcement(email=True)
    fanout.run()
    assert not EmailLog.objects.filter(template="announcement", account__in=[signup, reset, changed]).exists()
    assert AnnouncementDispatch.objects.get().suppressed_count == 3


@pytest.mark.srs("AT-CNT-06", "FR-CNT-16", "FR-REG-20")
def test_at_cnt_06_preference_never_suppresses_registration_qr_or_payment_emails():
    """AT-CNT-06 (4.6b2 completion): `announcement_email=False` never suppresses `registration_confirmed`
    (with its QR PNG) or `registration_payment_confirmed`."""
    from apps.accounts.models import Role
    from tests.festival.fest_helpers import make_account
    from tests.registrations.helpers import make_event, set_confirmed

    participant = make_account(Role.PARTICIPANT)
    NotificationPreference.objects.create(account=participant, announcement_email=False)
    event = make_event(title="AT-CNT-06 Event", fee=5000, capacity=10, base_coin_reward=10)
    reg = set_confirmed(participant, event)
    order = reg.order
    rows = [
        queue(participant, Template.REGISTRATION_CONFIRMED, purpose=reg.ref),
        queue(participant, Template.REGISTRATION_PAYMENT_CONFIRMED, purpose=order.ref),
    ]
    mail.outbox.clear()
    for row in rows:
        assert deliver(row.pk) == "SENT"
    assert len(mail.outbox) == 2
    assert len(mail.outbox[0].attachments) == 1
    assert mail.outbox[0].attachments[0][0] == f"qr-{reg.ref}.png"
