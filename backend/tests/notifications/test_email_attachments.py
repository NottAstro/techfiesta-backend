# ruff: noqa: S101
"""Generic attachment hook & preview annotation tests in notifications (slice 4.6b2)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounts.models import Role
from apps.notifications import template_versions
from apps.notifications.models import EmailLog
from apps.notifications.service import deliver, queue_email
from apps.notifications.templates import (
    REGISTRY,
    Attachment,
    Kind,
    Placeholder,
    Selection,
    Template,
    TemplateSpec,
    render_selection,
)
from tests.festival.fest_helpers import make_account

pytestmark = pytest.mark.django_db


def test_attachment_dataclass_and_template_spec_defaults():
    spec = REGISTRY["password_changed"]
    assert spec.attachments is None
    assert spec.attachment_note is None

    conf_spec = REGISTRY["registration_confirmed"]
    assert conf_spec.attachments is not None
    assert conf_spec.attachment_note == "QR code attached"

    pay_spec = REGISTRY["registration_payment_confirmed"]
    assert pay_spec.attachments is None
    assert pay_spec.attachment_note is None


def test_preview_appends_attachment_note_without_calling_providers_or_mutating_db():
    admin = make_account(Role.ADMIN)
    assert admin.pk is not None

    before_logs = EmailLog.objects.count()
    preview = template_versions.preview(
        "registration_confirmed",
        "Subject {{ name }}",
        "{{ greeting }}\n\nRef {{ registration_ref }} for {{ event_title }}.",
    )
    assert set(preview) == {"subject", "body"}
    assert preview["body"].endswith("\n\n[QR code attached]")
    assert EmailLog.objects.count() == before_logs

    plain = template_versions.preview(
        "registration_payment_confirmed",
        "Payment for {{ name }}",
        "{{ greeting }}\n\nPaid {{ amount }} for {{ order_ref }} ({{ events }}).",
    )
    assert set(plain) == {"subject", "body"}
    assert "[QR code attached]" not in plain["body"]


def test_render_selection_and_deliver_forward_attachments_cleanly(monkeypatch):
    participant = make_account(Role.PARTICIPANT)
    spec = TemplateSpec(
        key="probe_attachment_template",
        label="Probe attachment",
        trigger="Probe",
        kind=Kind.NOTICE,
        placeholders=(Placeholder("name", "Name", "Priya", required=True),),
        subject="Hi {{ name }}",
        body="Body {{ name }}",
        providers={"name": lambda ctx: ctx.row.recipient},
        attachments=lambda ctx: (
            Attachment(filename="probe.png", content=b"\x89PNG\r\n\x1a\nPROBE", mimetype="image/png"),
        ),
        attachment_note="Probe attached",
    )
    monkeypatch.setitem(REGISTRY, spec.key, spec)
    row = queue_email(
        Template.PASSWORD_CHANGED,
        account=participant,
        trigger="probe",
        correlation_id=uuid.uuid4(),
        purpose="probe",
    )
    EmailLog.objects.filter(pk=row.pk).update(template=spec.key)
    row.refresh_from_db()

    mail.outbox.clear()
    assert deliver(row.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    assert len(mail.outbox) == 1
    assert mail.outbox[0].attachments == [("probe.png", b"\x89PNG\r\n\x1a\nPROBE", "image/png")]
    rendered = render_selection(row, Selection(subject="Hi {{ name }}", body="Body {{ name }}", version=None))
    assert rendered.attachments == (
        Attachment(filename="probe.png", content=b"\x89PNG\r\n\x1a\nPROBE", mimetype="image/png"),
    )
