"""Secrets never reach log output (NFR-SEC-4; FR-RBAC-14h for temporary passwords)."""

import logging

import pytest
from django.conf import settings

from apps.core.logging import REDACTED, RedactSecretsFilter

pytestmark = pytest.mark.srs("NFR-SEC-4", "FR-RBAC-14h", scope="infrastructure")


def _record(msg, args=(), **extra):
    record = logging.LogRecord("test", logging.INFO, __file__, 1, msg, args, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_key_value_secrets_in_the_formatted_message_are_masked():
    record = _record("login attempt password=%s token: %s ok", ("hunter2", "abc.def"))
    assert RedactSecretsFilter().filter(record) is True
    out = record.getMessage()
    assert "hunter2" not in out
    assert "abc.def" not in out
    assert out.count(REDACTED) == 2
    assert out.endswith(" ok")


def test_secret_keys_inside_mapping_arguments_are_masked_and_other_keys_kept():
    record = _record(
        "payload %s", ({"password": "hunter2", "email": "a@example.com", "nested": {"otp": "123456"}},)
    )
    RedactSecretsFilter().filter(record)
    out = record.getMessage()
    assert "hunter2" not in out
    assert "123456" not in out
    assert "a@example.com" in out


def test_secret_attributes_passed_through_extra_are_masked():
    record = _record("signup", temporary_password="Xy7!pQ", otp_code="654321", account_id=42)
    RedactSecretsFilter().filter(record)
    assert record.temporary_password == REDACTED
    assert record.otp_code == REDACTED
    assert record.account_id == 42


def test_messages_without_secrets_are_unchanged():
    record = _record("health check %s in %d ms", ("ok", 12))
    RedactSecretsFilter().filter(record)
    assert record.getMessage() == "health check ok in 12 ms"


def test_redaction_filter_is_attached_to_the_console_handler():
    handler = settings.LOGGING["handlers"]["console"]
    assert "redact_secrets" in handler["filters"]
    assert settings.LOGGING["filters"]["redact_secrets"]["()"] == "apps.core.logging.RedactSecretsFilter"
