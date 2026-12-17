# ruff: noqa: E501, S101
"""Slice 4.6b2: delivery-time currency guards (`CredentialNotCurrent` -> FAILED / not-current)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.notifications.models import EmailLog
from apps.notifications.service import deliver as deliver_email
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from apps.registrations import qr
from apps.registrations.models import Registration, RegistrationOrder
from tests.festival.fest_helpers import admin_client, send
from tests.registrations.helpers import checkout, make_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.mark.srs("FR-REG-20", "FR-REG-35")
def test_cancelled_or_invalidated_registration_before_delivery_marks_not_current_and_sends_nothing(shopper):
    account, client = shopper
    event = make_event(title="Cancelled Later", fee=0, capacity=5)
    created = checkout(client, [event], 0)
    assert created.status_code == 201
    order_ref = created.json()["order"]["order_id"]

    reg = Registration.objects.get(order__ref=order_ref)
    row = EmailLog.objects.get(template="registration_confirmed", purpose=reg.ref)

    Registration.objects.filter(pk=reg.pk).update(qr_invalidated_at=timezone.now())
    mail.outbox.clear()
    assert deliver_email(row.pk, now=timezone.now() + timedelta(seconds=1)) == "FAILED"
    row.refresh_from_db()
    assert (row.state, row.last_error, row.attempts) == ("FAILED", "not-current", 0)
    assert mail.outbox == []


@pytest.mark.srs("FR-REG-20", "FR-REG-22")
def test_checked_in_registration_before_email_delivery_still_delivers_qr_attachment(shopper):
    account, client = shopper
    event = make_event(title="Fast Gate", fee=0, capacity=5)
    created = checkout(client, [event], 0)
    assert created.status_code == 201
    reg = Registration.objects.select_related("event").get(order__ref=created.json()["order"]["order_id"])
    row = EmailLog.objects.get(template="registration_confirmed", purpose=reg.ref)

    admin = admin_client()
    for target, expected in (("REGISTRATION_CLOSED", "REGISTRATION_OPEN"), ("LIVE", "REGISTRATION_CLOSED")):
        event.refresh_from_db()
        assert event.state == expected
        moved = send(
            admin,
            "POST",
            f"/api/admin/events/{event.pk}/transition",
            {"to": target, "expected_state": event.state, "reason": "Open check-in"},
        )
        assert moved.status_code == 200, moved.content

    scan = send(
        admin,
        "POST",
        "/api/staff/checkin/scan",
        {"event_id": event.pk, "payload": qr.payload(event_ref=reg.event.ref, token=reg.qr_token)},
    )
    assert scan.status_code == 200, scan.content
    reg.refresh_from_db()
    assert reg.state == "CHECKED_IN"

    mail.outbox.clear()
    assert deliver_email(row.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    assert len(mail.outbox) == 1
    assert len(mail.outbox[0].attachments) == 1


@pytest.mark.srs("FR-CNT-13")
def test_payment_confirmed_not_sent_when_order_is_not_paid(shopper):
    account, client = shopper
    event = make_event(fee=5000, capacity=5)
    created = checkout(client, [event], 5000)
    assert created.status_code == 201
    order_ref = created.json()["order"]["order_id"]
    assert RegistrationOrder.objects.get(ref=order_ref).state == "AWAITING_PAYMENT"

    row = queue_email(
        Template.REGISTRATION_PAYMENT_CONFIRMED,
        account=account,
        trigger="registration_payment_confirmed",
        correlation_id=uuid.uuid4(),
        purpose=order_ref,
    )
    mail.outbox.clear()
    assert deliver_email(row.pk, now=timezone.now() + timedelta(seconds=1)) == "FAILED"
    row.refresh_from_db()
    assert (row.state, row.last_error, row.attempts) == ("FAILED", "not-current", 0)
    assert mail.outbox == []
