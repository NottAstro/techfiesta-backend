# ruff: noqa: E501, S101
"""AT-CNT-05 & FR-REG-20: confirmation emails carry the per-event signed QR PNG (slice 4.6b2).

Checks that a paid confirmation across multiple events queues one `registration_confirmed` email per
confirmed registration (plus one `registration_payment_confirmed` email for the paid order), each
confirmation email attaches `qr-<RG-ref>.png` (`image/png`) matching `segno`'s error-M rendering byte for
byte, Admin-edited `registration_confirmed` templates preserve the attachment (N-3), and raw `qr_token`
is never placed in the email body.
"""

from __future__ import annotations

from datetime import timedelta
from io import BytesIO

import pytest
import segno
from django.core import mail
from django.utils import timezone

from apps.notifications.models import EmailLog
from apps.notifications.service import deliver as deliver_email
from apps.registrations import qr
from apps.registrations.models import Registration, RegistrationOrder
from tests.festival.fest_helpers import admin_client
from tests.notifications.template_helpers import put_template
from tests.registrations.test_confirmation import deliver as deliver_webhook
from tests.registrations.test_confirmation import start

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


def _deliver_all(*, template: str | None = None) -> list[EmailLog]:
    qs = EmailLog.objects.filter(state="PENDING").order_by("id")
    if template is not None:
        qs = qs.filter(template=template)
    rows = list(qs)
    for row in rows:
        assert deliver_email(row.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    return rows


@pytest.mark.srs("AT-CNT-05", "FR-REG-20", "FR-CNT-13")
def test_at_cnt_05_paid_order_emails_per_event_qr_png_matching_segno_byte_for_byte(shopper):
    """AT-CNT-05 / FR-REG-20: paid capture for 3 events queues 3 `registration_confirmed` emails whose
    `qr-<RG-ref>.png` PNG attachments match `segno.make(payload, error='m')` byte-for-byte."""
    from tests.registrations.helpers import make_event

    account, client = shopper
    events = [
        make_event(title="Robo Soccer", fee=10000, capacity=5, base_coin_reward=25),
        make_event(title="Code Sprint", fee=15000, capacity=5, base_coin_reward=0),
        make_event(title="Circuit Design", fee=5000, capacity=5, base_coin_reward=10),
    ]
    payment, order_ref = start(client, events, 30000)
    response = deliver_webhook(payment)
    assert response.status_code == 200, response.content

    order = RegistrationOrder.objects.get(ref=order_ref)
    children = list(Registration.objects.filter(order=order).select_related("event").order_by("id"))
    assert len(children) == 3

    conf_logs = list(
        EmailLog.objects.filter(template="registration_confirmed", account=account).order_by("id")
    )
    pay_logs = list(
        EmailLog.objects.filter(template="registration_payment_confirmed", account=account).order_by("id")
    )
    assert len(conf_logs) == 3
    assert [log.purpose for log in conf_logs] == [c.ref for c in children]
    assert len(pay_logs) == 1 and pay_logs[0].purpose == order_ref

    mail.outbox.clear()
    _deliver_all()
    assert len(mail.outbox) == 4

    by_filename: dict[str, mail.EmailMessage] = {}
    payment_messages = []
    for msg in mail.outbox:
        assert msg.to == [account.email]
        if msg.attachments:
            assert len(msg.attachments) == 1
            filename, content, mimetype = msg.attachments[0]
            assert mimetype == "image/png"
            by_filename[filename] = msg
        else:
            payment_messages.append(msg)

    assert len(payment_messages) == 1
    assert order_ref in payment_messages[0].body
    assert set(by_filename) == {f"qr-{child.ref}.png" for child in children}

    for child in children:
        msg = by_filename[f"qr-{child.ref}.png"]
        assert child.ref in msg.body
        assert child.event.title in msg.body
        assert child.qr_token and child.qr_token not in msg.body

        expected_payload = qr.payload(event_ref=child.event.ref, token=child.qr_token)
        buf = BytesIO()
        segno.make(expected_payload, error="m", micro=False).save(buf, kind="png", scale=6, border=4)
        _, content, _ = msg.attachments[0]
        assert content == buf.getvalue()
        assert content.startswith(b"\x89PNG\r\n\x1a\n")


@pytest.mark.srs("AT-CNT-05", "FR-REG-20", "FR-CNT-15")
def test_admin_edited_registration_confirmed_template_keeps_qr_attachment(shopper):
    """N-3 guard: selecting an Admin-edited version still invokes the spec's attachment provider."""
    from tests.registrations.helpers import make_event

    admin = admin_client()
    saved = put_template(
        admin,
        "registration_confirmed",
        "Confirmed for {{ name }}",
        "{{ greeting }}\n\nRegistration {{ registration_ref }} for {{ event_title }} is ready.\n",
        reason="4.6b2 admin version preserves QR attachment",
    )
    assert saved.status_code == 200, saved.content

    account, client = shopper
    event = make_event(title="Hack Night", fee=5000, capacity=4, base_coin_reward=10)
    payment, order_ref = start(client, [event], 5000)
    assert deliver_webhook(payment).status_code == 200

    mail.outbox.clear()
    _deliver_all(template="registration_confirmed")
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    reg = Registration.objects.select_related("event").get(order__ref=order_ref)
    assert msg.subject == f"Confirmed for {account.full_name}"
    assert reg.ref in msg.body
    assert len(msg.attachments) == 1
    filename, content, mimetype = msg.attachments[0]
    assert filename == f"qr-{reg.ref}.png" and mimetype == "image/png"
    assert content == qr.render_png(event_ref=reg.event.ref, token=reg.qr_token)
