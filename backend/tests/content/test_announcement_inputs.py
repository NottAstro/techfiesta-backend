# ruff: noqa: E501, S101  (test assertions)
"""Every input of the announcement API is checked before any query (4.7b1 plan 11; FR-CNT-7; TD-14, TD-35):
400 or 404, never a 500, and nothing is written."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.conf import settings
from django.utils import timezone

from apps.content.models import Announcement
from tests.content.announcement_helpers import (
    ADMIN_URL,
    admin_client,
    audit_rows,
    create,
    make_announcement,
    refused,
    send,
    url,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

GOOD = {"title": "A fine title", "body": "A body.", "severity": "INFO"}
SOON = (timezone.now() + timedelta(days=1)).isoformat()


@pytest.mark.srs("FR-CNT-7")
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", None),
        ("title", 5),
        ("title", ""),
        ("title", "   "),
        ("title", "a"),
        ("title", "x" * 151),
        ("title", "NUL\x00in title"),
        ("title", "line\nbreak"),
        ("title", "tab\there"),
        ("title", "Encoded =?utf-8?q?word?="),
        ("title", "\u202ebidi"),
        ("body", None),
        ("body", 7),
        ("body", ""),
        ("body", "  \n "),
        ("body", "y" * 5001),
        ("body", "NUL\x00body"),
        ("body", "bell\x07"),
        ("body", "sep\u2028sep"),
        ("severity", None),
        ("severity", "info"),
        ("severity", "LOW"),
        ("severity", 1),
        ("event_id", True),
        ("event_id", 0),
        ("event_id", -1),
        ("event_id", "7"),
        ("event_id", 1.5),
        ("event_id", 2**31),
        ("published_at", "tomorrow"),
        ("published_at", "2027-02-01T10:00:00"),  # no offset
        ("published_at", 5),
        ("published_at", "x" * 41),
        ("expires_at", "2027-02-01"),
        ("is_pinned", "true"),
        ("is_pinned", 1),
        ("is_pinned", None),
        ("email_dispatch", "yes"),
        ("email_dispatch", 1),
        ("acknowledge_email_irrevocable", "true"),
        ("acknowledge_email_irrevocable", 1),
    ],
)
def test_a_bad_value_is_a_400_naming_the_field_and_writes_nothing(field, value):
    """Mutation caught: a value coerced (a boolean as an integer), or one reaching the database (NUL, a
    control character)."""
    client = admin_client()
    body = {**GOOD, field: value}
    if field in {"title", "body", "severity"} and value is None:
        body = {k: v for k, v in GOOD.items() if k != field} | {field: None}
    response = send(client, "POST", ADMIN_URL, body)
    result = refused(response)
    assert field in result["errors"], result
    assert not Announcement.objects.exists() and not audit_rows("content.announcement_created").exists()


@pytest.mark.srs("FR-CNT-7")
def test_required_fields_missing_are_reported_together_and_unknown_keys_are_refused():
    client = admin_client()
    result = refused(send(client, "POST", ADMIN_URL, {}))
    assert set(result["errors"]) == {"title", "body", "severity"}
    unknown = refused(
        send(client, "POST", ADMIN_URL, {**GOOD, "ref": "AN-AAAAAAAA", "version": 3, "created_by": 1})
    )
    assert set(unknown["errors"]) == {"ref", "version", "created_by"}
    assert not Announcement.objects.exists()
    for not_object in ("a string", 5, [1], None):
        response = client.generic(
            "POST",
            ADMIN_URL,
            json.dumps(not_object),
            "application/json",
            HTTP_X_CSRFTOKEN=client.cookies[settings.CSRF_COOKIE_NAME].value,
        )
        assert response.status_code == 400, not_object


@pytest.mark.srs("FR-CNT-7")
def test_the_body_may_hold_markdown_line_breaks_and_tabs_and_is_stored_as_typed_source():
    client = admin_client()
    source = "# Heading\n\n- one\n- two\n\n[link](https://example.org) <b>raw</b>\n\tindented"
    row = create(client, body=source).json()["announcement"]
    assert row["body"] == source  # source, not rendered: the portal renders it with raw HTML disabled


@pytest.mark.srs("FR-CNT-7")
@pytest.mark.parametrize(
    "extra",
    [
        {"version": None},
        {"version": True},
        {"version": 0},
        {"version": "1"},
        {"version": 2**31},
        {"version": 1, "reason": 5},
        {"version": 1, "reason": "NUL\x00reason"},
        {"version": 1, "reason": "x" * 2001},
        {"version": 1, "ref": "AN-AAAAAAAA"},
    ],
)
def test_the_edit_checks_version_and_reason_before_any_lookup(extra):
    client = admin_client()
    row = create(client).json()["announcement"]
    result = refused(send(client, "PATCH", url(row), {"title": "Changed", **extra}))
    assert result["errors"]
    assert Announcement.objects.get(ref=row["id"]).title != "Changed"


@pytest.mark.srs("FR-CNT-10")
@pytest.mark.parametrize(
    "body",
    [
        {"reason": "ok"},
        {"version": "1", "reason": "ok"},
        {"version": 1},
        {"version": 1, "reason": ""},
        {"version": 1, "reason": 7},
        {"version": 1, "reason": "NUL\x00"},
        {"version": 1, "reason": "x" * 2001},
        {"version": 1, "reason": "ok", "extra": 1},
    ],
)
def test_unpublish_checks_its_body(body):
    client = admin_client()
    row = make_announcement()
    refused(send(client, "POST", url(row.ref, "/unpublish"), body))
    assert Announcement.objects.get(pk=row.pk).unpublished_at is None


@pytest.mark.srs("FR-CNT-7")
def test_a_malformed_reference_is_the_catch_all_404_for_every_method_and_never_a_500():
    client = admin_client()
    for ref in (
        "AN-1234567",
        "AN-123456789",
        "AN-1234567U",
        "an-12345678",
        "AN-12345678/",
        "AN-%00",
        "%00",
        "x",
    ):
        for method, suffix in (("GET", ""), ("PATCH", ""), ("POST", "/unpublish"), ("GET", "/deliveries")):
            response = send(client, method, f"{ADMIN_URL}/{ref}{suffix}", {"version": 1, "reason": "x"})
            assert response.status_code == 404, (ref, method, response.status_code)
    assert send(client, "GET", url("AN-ZZZZZZZZ")).status_code == 404  # well formed, absent


@pytest.mark.srs("FR-CNT-7")
def test_the_bounds_hold_at_the_edges():
    client = admin_client()
    assert create(client, title="ab").status_code == 201
    assert create(client, title="x" * 150).status_code == 201
    assert create(client, body="y" * 5000).status_code == 201
    assert create(client, event_id=None).status_code == 201
    assert Announcement.objects.count() == 4
