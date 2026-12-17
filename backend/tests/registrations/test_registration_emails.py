# ruff: noqa: E501, S101
"""Slice 4.6b2: registration & payment confirmation email queuing, content, zero-total, and render memo."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounts.models import AccountState
from apps.notifications.models import EmailLog, EmailTemplateVersion
from apps.notifications.service import deliver as deliver_email
from apps.notifications.templates import Selection, render_selection
from apps.registrations.models import Registration, RegistrationOrder
from tests.registrations.helpers import checkout, make_event, make_participant
from tests.registrations.test_confirmation import deliver as deliver_webhook
from tests.registrations.test_confirmation import start

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.mark.srs("FR-REG-20", "FR-PAY-3f")
def test_zero_total_checkout_queues_and_delivers_qr_email_without_payment_email(shopper):
    account, client = shopper
    event = make_event(title="Free Workshop", fee=0, capacity=5, base_coin_reward=15)
    created = checkout(client, [event], 0)
    assert created.status_code == 201, created.content
    order_ref = created.json()["order"]["order_id"]

    reg = Registration.objects.select_related("event").get(order__ref=order_ref)
    conf_logs = list(EmailLog.objects.filter(template="registration_confirmed", account=account))
    assert len(conf_logs) == 1 and conf_logs[0].purpose == reg.ref
    assert not EmailLog.objects.filter(template="registration_payment_confirmed", account=account).exists()

    mail.outbox.clear()
    assert deliver_email(conf_logs[0].pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert "Free Workshop" in msg.body and reg.ref in msg.body
    assert len(msg.attachments) == 1
    filename, content, mimetype = msg.attachments[0]
    assert (filename, mimetype) == (f"qr-{reg.ref}.png", "image/png")
    assert content.startswith(b"\x89PNG\r\n\x1a\n")


@pytest.mark.srs("FR-CNT-13")
def test_payment_confirmed_email_formats_rupees_and_event_titles_without_attachments(shopper):
    account, client = shopper
    events = [
        make_event(title="Beta Talk", fee=49950, capacity=5),
        make_event(title="Alpha Lab", fee=100, capacity=5),
    ]
    payment, order_ref = start(client, events, 50050)
    assert deliver_webhook(payment).status_code == 200

    pay_log = EmailLog.objects.get(template="registration_payment_confirmed", account=account)
    assert pay_log.purpose == order_ref
    mail.outbox.clear()
    assert deliver_email(pay_log.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert msg.attachments == []
    assert order_ref in msg.body
    assert "Rs 500.50" in msg.body
    assert "Beta Talk, Alpha Lab" in msg.body


@pytest.mark.srs("FR-REG-20")
def test_held_registration_for_non_active_account_queues_no_qr_email_until_confirmed(shopper):
    account, client = shopper
    event = make_event(fee=5000, capacity=5)
    payment, order_ref = start(client, [event], 5000)
    type(account).objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)
    assert deliver_webhook(payment).status_code == 200

    reg = Registration.objects.get(order__ref=order_ref)
    assert reg.state == "PENDING_TEAM_CONFIRMATION"
    assert not EmailLog.objects.filter(template="registration_confirmed", account=account).exists()
    assert EmailLog.objects.filter(template="registration_payment_confirmed", account=account).exists()


@pytest.mark.srs("FR-REG-20", scope="infrastructure")
def test_render_selection_queries_registration_once_for_body_and_qr_attachment(
    shopper, django_assert_num_queries
):
    account, client = shopper
    event = make_event(title="Memo Check", fee=0, capacity=5)
    created = checkout(client, [event], 0)
    assert created.status_code == 201
    row = EmailLog.objects.get(template="registration_confirmed", account=account)
    selection = Selection(
        subject="Subject {{ registration_ref }}",
        body="{{ greeting }} {{ registration_ref }} {{ event_title }}",
        version=None,
    )
    # 1 query for Registration (+event via select_related) + 1 query for Account if greeting reads account.
    with django_assert_num_queries(2):
        rendered = render_selection(row, selection)
    assert len(rendered.attachments) == 1
    assert isinstance(EmailTemplateVersion.objects.count(), int)
    assert RegistrationOrder.objects.filter(payer=account).exists()
    assert make_participant().pk != account.pk
