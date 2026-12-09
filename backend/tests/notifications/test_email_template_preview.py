# ruff: noqa: S101  (test assertions)
"""The preview route validates like a save, shows fixed sample values, and mints and writes nothing (4.7a
plan §6; review M-2). FR-CNT-15; FR-DATA-25, FR-DATA-29, TB-47."""

from __future__ import annotations

import dataclasses

import pytest
from django.core import mail

from apps.accounts import credentials
from apps.accounts.models import CredentialSetupToken, EmailOtp
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog, EmailTemplateVersion
from apps.notifications.templates import REGISTRY
from tests.festival.fest_helpers import admin_client, refused, send
from tests.notifications.template_helpers import put_template, template_url

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

COUNTED = (EmailOtp, CredentialSetupToken, EmailLog, AuditLog, EmailTemplateVersion)


def _counts() -> list[int]:
    return [model.objects.count() for model in COUNTED]


def _boom(*args, **kwargs):
    raise AssertionError("the preview called a value provider or a mint")


def _forbid_every_value_source(monkeypatch) -> None:
    monkeypatch.setattr(credentials, "mint_otp_for_email", _boom)
    monkeypatch.setattr(credentials, "mint_setup_link_for_email", _boom)
    for key, spec in list(REGISTRY.items()):
        monkeypatch.setitem(
            REGISTRY, key, dataclasses.replace(spec, providers={name: _boom for name in spec.providers})
        )


@pytest.mark.srs("FR-CNT-15", "FR-DATA-25", scope="infrastructure")
@pytest.mark.parametrize("key", list(REGISTRY))
def test_a_valid_preview_mints_nothing_calls_no_provider_and_writes_nothing(key, monkeypatch):
    """M-2. Mutation caught: a preview that renders through the providers (it would mint an OTP or setup
    link, or touch the account), or one that saves, logs, audits or sends."""
    client = admin_client()
    spec = REGISTRY[key]
    before = _counts()
    _forbid_every_value_source(monkeypatch)
    response = send(
        client, "POST", template_url(key, "/preview"), {"subject": spec.subject, "body": spec.body}
    )
    assert response.status_code == 200, response.content
    shown = response.json()["preview"]
    assert set(shown) == {"subject", "body"}
    assert "{{" not in shown["subject"] + shown["body"]  # every placeholder was filled with a sample
    assert _counts() == before and mail.outbox == []


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_the_preview_uses_fixed_sample_values_and_shows_html_as_text():
    client = admin_client()
    body = "{{ greeting }}\n\nCode: {{ code }} <b>x</b>\n{{ validity_minutes }} min"
    shown = send(
        client, "POST", template_url("signup_otp", "/preview"), {"subject": "Hi {{ name }}", "body": body}
    ).json()["preview"]
    assert shown["subject"] == "Hi Sample Name"
    assert shown["body"] == "Hello Sample Name,\n\nCode: 000000 <b>x</b>\n10 min"
    link = send(client, "POST", template_url("staff_setup_link", "/preview"), {
        "subject": "Set up", "body": "{{ setup_link }}\n{{ validity_hours }}",
    }).json()["preview"]["body"]  # fmt: skip
    assert link.startswith("https://") and "?token=example" in link


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
@pytest.mark.parametrize(
    ("key", "subject", "body"),
    [
        ("signup_otp", "Hi", "no code here"),  # a required placeholder missing
        ("signup_otp", "Hi {{ code }}", "{{ code }}"),  # a credential in the subject
        ("signup_otp", "Hi", "{{ code }} https://evil.example"),  # a link
        ("signup_otp", "Hi", "{{ code }} 1234"),  # a decoy code
        ("password_changed", "Hi", "{{ changed_at }} write to a@evil.example"),  # SECURITY: any @
        ("external_approved", "Hi\nthere", "ok"),  # a subject of two lines
        ("external_approved", "Hi", "{{ nope }}"),  # an unknown placeholder
        ("external_approved", "", "ok"),  # a blank subject
        ("external_approved", "Hi", "x" * 10_001),  # past the body cap
    ],
)
def test_a_preview_is_refused_with_the_same_errors_a_save_gives(key, subject, body):
    """M-2. Mutation caught: a preview that skips a rule (it would show a text the save then refuses)."""
    client = admin_client()
    preview = refused(send(client, "POST", template_url(key, "/preview"), {"subject": subject, "body": body}))
    save = refused(put_template(client, key, subject, body))
    assert preview["errors"] and preview["errors"] == save["errors"]


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_a_preview_asks_only_for_subject_and_body_and_an_unknown_key_is_404():
    client = admin_client()
    body = refused(
        send(
            client,
            "POST",
            template_url("signup_otp", "/preview"),
            {"subject": "a", "body": "{{ code }}", "x": 1},
        )
    )
    assert body["errors"] == {"x": "This field is not accepted."}
    refused(send(client, "POST", template_url("signup_otp", "/preview"), {"subject": "a"}))
    refused(
        send(client, "POST", template_url("nope", "/preview"), {"subject": "a", "body": "b"}),
        404,
        "NOT_FOUND",
    )
