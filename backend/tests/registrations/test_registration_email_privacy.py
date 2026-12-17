# ruff: noqa: E501, S101
"""Slice 4.6b2: registration & payment email privacy invariants."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.notifications.models import EmailLog
from apps.notifications.service import deliver as deliver_email
from apps.registrations.models import Registration
from tests.registrations.helpers import make_event
from tests.registrations.test_confirmation import deliver as deliver_webhook
from tests.registrations.test_confirmation import start

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.mark.srs("NFR-PRIV-1", "FR-REG-20", scope="infrastructure")
def test_confirmation_emails_never_persist_body_or_leak_raw_qr_token_in_log_or_body(shopper):
    account, client = shopper
    event = make_event(title="Private Summit", fee=7500, capacity=5, base_coin_reward=20)
    payment, order_ref = start(client, [event], 7500)
    assert deliver_webhook(payment).status_code == 200

    reg = Registration.objects.get(order__ref=order_ref)
    assert reg.qr_token is not None

    rows = list(EmailLog.objects.filter(account=account).order_by("id"))
    assert len(rows) == 2
    field_names = {f.name for f in EmailLog._meta.fields}
    assert "body" not in field_names and "subject" not in field_names
    for row in rows:
        assert reg.qr_token not in row.purpose
        assert reg.qr_token not in row.last_error

    mail.outbox.clear()
    for row in rows:
        assert deliver_email(row.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"

    assert len(mail.outbox) == 2
    for msg in mail.outbox:
        assert reg.qr_token not in msg.subject
        assert reg.qr_token not in msg.body
        assert payment.gateway_order_id not in msg.body
