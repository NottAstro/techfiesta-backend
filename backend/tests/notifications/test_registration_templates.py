# ruff: noqa: S101
"""Admin template editor & preview tests for registration emails (slice 4.6b2)."""

from __future__ import annotations

import pytest

from apps.notifications.templates import REGISTRY
from tests.festival.fest_helpers import admin_client, send
from tests.notifications.template_helpers import TEMPLATES, put_template, template_url

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-CNT-15", "FR-REG-20")
def test_registration_templates_appear_in_admin_api_with_qr_preview_note():
    admin = admin_client()
    listing = admin.get(TEMPLATES).json()
    keys = [row["key"] for row in listing["results"]]
    assert keys == list(REGISTRY)
    assert "registration_confirmed" in keys
    assert "registration_payment_confirmed" in keys

    detail = admin.get(template_url("registration_confirmed")).json()["template"]
    assert set(detail) == {"key", "label", "trigger", "kind", "placeholders", "rules", "built_in", "current"}

    preview = send(
        admin,
        "POST",
        template_url("registration_confirmed", "/preview"),
        {
            "subject": "Techfiesta for {{ name }}",
            "body": "{{ greeting }}\n\nConfirmed {{ registration_ref }} for {{ event_title }}.",
        },
    )
    assert preview.status_code == 200, preview.content
    assert preview.json()["preview"]["body"].endswith("\n\n[QR code attached]")

    pay_preview = send(
        admin,
        "POST",
        template_url("registration_payment_confirmed", "/preview"),
        {
            "subject": "Payment for {{ name }}",
            "body": "{{ greeting }}\n\nPaid {{ amount }} for {{ order_ref }} ({{ events }}).",
        },
    )
    assert pay_preview.status_code == 200, pay_preview.content
    assert "[QR code attached]" not in pay_preview.json()["preview"]["body"]


@pytest.mark.srs("FR-CNT-15")
def test_registration_confirmed_edit_and_reset_roundtrip():
    admin = admin_client()
    saved = put_template(
        admin,
        "registration_confirmed",
        "Confirmed for {{ name }}",
        "{{ greeting }}\n\nPass {{ registration_ref }} for {{ event_title }}.\n",
        reason="4.6b2 custom wording",
    )
    assert saved.status_code == 200, saved.content
    assert saved.json()["template"]["current"]["version"] == 1

    reset = send(
        admin,
        "POST",
        template_url("registration_confirmed", "/reset"),
        {"version": 1, "reason": "Back to built-in"},
    )
    assert reset.status_code == 200, reset.content
    assert reset.json()["template"]["current"]["source"] == "RESET"
