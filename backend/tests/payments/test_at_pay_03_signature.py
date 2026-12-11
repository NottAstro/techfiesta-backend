"""AT-PAY-03 / FR-PAY-6 / FR-API-23: a webhook that fails verification is rejected, logged as a security
event, and changes nothing; verification precedes parsing (plan section 6.2 steps 2 to 4; reviews M-1, M-2,
L-2)."""

from __future__ import annotations

import hmac
import logging

import pytest
from django.test import Client

from apps.audit.models import AuditLog
from apps.payments import clock
from apps.payments.adapters import fake
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment, WebhookReceipt
from tests.payments import stub
from tests.payments.helpers import WEBHOOK, capture_event, payer, refresh, signed_in, started, webhook

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def rejected_rows():
    return list(AuditLog.objects.filter(action="payments.webhook_rejected").order_by("id"))


@pytest.fixture
def pending(probe):
    account = payer()
    return started(signed_in(account), stub.make_target(account.pk))


def now_stamp() -> int:
    return int(clock.now().timestamp())


def good(payment) -> bytes:
    return capture_event(payment)


def assert_rejected(response, code: str, payment: Payment, caplog) -> None:
    assert response.status_code == 400, response.content
    body = response.json()
    assert (
        body["ok"] is False and body["code"] == "VALIDATION_FAILED" and body["message"] == "Webhook rejected."
    )
    assert body["errors"] == {}
    rows = rejected_rows()
    assert len(rows) == 1 and rows[0].metadata["reason_code"] == code
    assert rows[0].actor_role == "SYSTEM" and rows[0].source_address is not None
    assert set(rows[0].metadata) == {"reason_code", "body_bytes", "body_sha256"}
    assert any(r.levelno == logging.WARNING and code in r.getMessage() for r in caplog.records)
    assert not WebhookReceipt.objects.exists()  # no receipt
    assert refresh(payment).state == "PENDING"  # no state change


@pytest.mark.srs("AT-PAY-03", "FR-PAY-6", "FR-API-23")
@pytest.mark.parametrize(
    "case",
    [
        "no_header",
        "wrong_secret",
        "tampered_byte",
        "stale",
        "future",
        "other_bodys_signature",
        "empty",
        "too_large",
        "garbage_header",
        "invalid_json_bad_signature",
    ],
)
def test_AT_PAY_03_every_unverified_webhook_is_rejected_logged_and_changes_nothing(pending, caplog, case):
    """Mutation (expected, not yet run): trusting any one input (skipping `verify`) lets its case through."""
    body = good(pending)
    secret = fake.settings.PAYMENT_WEBHOOK_SECRETS[0]
    stamp = now_stamp()
    code = "SIGNATURE_INVALID"
    headers = sim.signed_headers(body, secret=secret, timestamp=stamp)
    if case == "no_header":
        headers, code = {}, "SIGNATURE_MISSING"
    elif case == "wrong_secret":
        headers = sim.signed_headers(body, secret="not-the-secret-" + "x" * 40, timestamp=stamp)
    elif case == "tampered_byte":
        body = body.replace(b'"amount":', b'"amount": ', 1)
    elif case == "stale":
        headers, code = (
            sim.signed_headers(body, secret=secret, timestamp=stamp - 301),
            "TIMESTAMP_OUT_OF_RANGE",
        )
    elif case == "future":
        headers, code = (
            sim.signed_headers(body, secret=secret, timestamp=stamp + 61),
            "TIMESTAMP_OUT_OF_RANGE",
        )
    elif case == "other_bodys_signature":
        headers = sim.signed_headers(good(pending) + b" ", secret=secret, timestamp=stamp)
    elif case == "empty":
        body, headers, code = b"", sim.signed_headers(b"", secret=secret, timestamp=stamp), "MALFORMED"
    elif case == "too_large":
        body = b"x" * 65_537
        headers, code = sim.signed_headers(body, secret=secret, timestamp=stamp), "TOO_LARGE"
    elif case == "garbage_header":
        headers, code = {fake.HEADER: "t=abc,v1=zz"}, "MALFORMED"
    elif case == "invalid_json_bad_signature":
        body, headers = b"{not json", sim.signed_headers(b"{not json", secret="x" * 40, timestamp=stamp)
    response = webhook(body, headers=headers)
    assert_rejected(response, code, pending, caplog)
    if case == "too_large":
        assert rejected_rows()[0].metadata["body_bytes"] == 65_537


@pytest.mark.srs("AT-PAY-03", "FR-PAY-6")
def test_a_declared_oversize_body_is_refused_without_being_read(pending, caplog):
    client = Client()
    response = client.generic("POST", WEBHOOK, b"{}", "application/json", CONTENT_LENGTH="99999999")
    assert response.status_code == 400
    row = rejected_rows()[0]
    assert row.metadata["reason_code"] == "TOO_LARGE" and row.metadata["body_bytes"] == 99_999_999
    assert row.metadata["body_sha256"] is None  # nothing was read, so no hash of it


@pytest.mark.srs("AT-PAY-03", "FR-PAY-6")
def test_a_spy_proves_the_comparison_is_constant_time(pending, monkeypatch):
    calls = []
    real = hmac.compare_digest
    monkeypatch.setattr(hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    assert webhook(good(pending)).status_code == 200
    assert len(calls) == 2  # both configured secrets are always compared: no early exit


@pytest.mark.srs("FR-PAY-6")
def test_either_of_two_rotating_secrets_verifies(pending):
    second = fake.settings.PAYMENT_WEBHOOK_SECRETS[1]
    body = good(pending)
    assert (
        webhook(body, headers=sim.signed_headers(body, secret=second, timestamp=now_stamp())).status_code
        == 200
    )


@pytest.mark.srs("FR-PAY-6")
def test_a_secret_shorter_than_32_characters_never_verifies(pending, settings):
    settings.PAYMENT_WEBHOOK_SECRETS = ["short-secret"]
    body = good(pending)
    headers = sim.signed_headers(body, secret="short-secret", timestamp=now_stamp())
    assert webhook(body, headers=headers).status_code == 400
    settings.PAYMENT_WEBHOOK_SECRETS = []
    headers = sim.signed_headers(body, secret="x" * 40, timestamp=now_stamp())
    assert webhook(body, headers=headers).status_code == 400  # fail closed with no secret configured


@pytest.mark.srs("FR-PAY-6")
def test_a_rejected_body_and_signature_never_reach_a_log_line_or_an_audit_column(pending, caplog):
    secret_marker = "planted-card-4111111111111111-upi-someone@bank"
    body = sim.event_body(
        event="payment.captured", order_id="order_zz", payment_id="pay_zz", receipt=secret_marker, amount=5
    )
    webhook(body, headers={fake.HEADER: "t=1,v1=" + "0" * 64})
    row = rejected_rows()[0]
    text = repr(
        [
            row.metadata,
            row.reason,
            row.previous_status,
            row.new_status,
            row.target_id,
            *[r.getMessage() for r in caplog.records],
        ]
    )
    assert secret_marker not in text and "v1=" not in text and "4111111111111111" not in text
