# ruff: noqa: E501, S608  (long fixed SQL text and statements)
"""PY-19 / SD-88 (FR-AUD-1 "Payment"): the payment audit rows carry ids, states and counts only; no personal
value, card or UPI field, raw payload, signature or gateway secret reaches an audit column or a log line."""

from __future__ import annotations

import logging

import pytest
from django.db import connection

from apps.audit.models import AuditLog
from apps.core.logging import REDACTED, RedactSecretsFilter
from apps.payments import jobs
from apps.payments.adapters import fake
from apps.payments.adapters import fake_simulator as sim
from tests.payments import stub
from tests.payments.helpers import deliver, payer, refresh, signed_in, started, webhook

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PLANTED = ["4111111111111111", "someone@okbank", "Priya Planted-Name", "+919999912345", "wh-secret-planted"]


def payment_rows():
    return list(AuditLog.objects.filter(module="payments").order_by("id"))


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_every_payment_audit_row_has_exactly_the_planned_metadata_keys(probe, advance):
    account = payer()
    client = signed_in(account)
    paid = started(client, stub.make_target(account.pk))
    deliver(paid)
    lapsing = started(client, stub.make_target(account.pk))
    advance(40 * 60)
    jobs.expire_due()
    webhook(b"{}", headers={fake.HEADER: "t=1,v1=" + "0" * 64})
    rows = payment_rows()
    by_action = {}
    for row in rows:
        by_action.setdefault(row.action, []).append(row)
    assert set(by_action) == {
        "payments.initiated",
        "payments.state_changed",
        "payments.webhook_received",
        "payments.webhook_rejected",
    }
    keys = {
        "payments.initiated": {
            "payment",
            "flow",
            "target_type",
            "target_ref",
            "amount_paise",
            "currency",
            "expires_at",
            "deadline_source",
            "settings_version",
        },
        "payments.state_changed": {
            "payment",
            "source",
            "reason",
            "gateway_order_id",
            "gateway_payment_id",
            "applied_outcome",
        },
        "payments.webhook_received": {"provider", "event_kind", "event_key", "outcome", "verified"},
        "payments.webhook_rejected": {"reason_code", "body_bytes", "body_sha256"},
    }
    for action, group in by_action.items():
        assert all(set(row.metadata) == keys[action] for row in group), action
    assert all(row.correlation_id for row in rows) and refresh(lapsing).state == "EXPIRED"
    changed = by_action["payments.state_changed"]
    assert {(r.previous_status, r.new_status) for r in changed} >= {
        ("INITIATED", "PENDING"),
        ("PENDING", "SUCCESS"),
        ("PENDING", "EXPIRED"),
    }
    assert all(r.participant_id == account.pk for r in changed)


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_planted_personal_card_and_secret_values_never_reach_an_audit_column_or_a_log_line(probe, caplog):
    caplog.set_level(logging.DEBUG)
    account = payer()
    payment = started(signed_in(account), stub.make_target(account.pk))
    body = sim.event_body(
        event="payment.captured",
        order_id=payment.gateway_order_id,
        payment_id="pay_planted",
        receipt=payment.ref,
        amount=payment.amount_paise,
    )
    document = body.decode().replace(
        '"payload"',
        '"card":"4111111111111111","upi":"someone@okbank","name":"Priya Planted-Name","phone":"+919999912345","secret":"wh-secret-planted","payload"',
    )
    body = document.encode()
    assert webhook(body).status_code == 200
    webhook(
        b'{"card": "4111111111111111", "name": "Priya Planted-Name"}',
        headers={fake.HEADER: "t=1,v1=" + "0" * 64},
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT row_to_json(a)::text FROM audit_auditlog a")
        audit_text = " ".join(row[0] for row in cursor.fetchall())
    log_text = " ".join(record.getMessage() for record in caplog.records)
    for value in PLANTED:
        assert value not in audit_text, value
        assert value not in log_text, value


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_the_log_filter_masks_the_webhook_secrets_setting_by_its_name():
    record = logging.LogRecord(
        "x", logging.INFO, "f", 1, "TF_PAYMENT_WEBHOOK_SECRETS=%s", ("abc123def456",), None
    )
    RedactSecretsFilter().filter(record)
    assert REDACTED in record.msg and "abc123def456" not in record.msg
