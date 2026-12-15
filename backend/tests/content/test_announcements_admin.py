# ruff: noqa: E501, S101  (test assertions)
"""The Admin announcement API: create, edit, unpublish (4.7b1 plan 5.1 to 5.3; AN-3, AN-6, AN-7, AN-18, AN-19;
FR-CNT-6, FR-CNT-7, FR-CNT-10)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.content.announcements import derive_state
from apps.content.models import Announcement, AnnouncementDispatch
from tests.content.announcement_helpers import (
    ADMIN_URL,
    admin_client,
    audit_rows,
    create,
    make_announcement,
    make_dispatch,
    new_ref,
    refused,
    send,
    url,
)
from tests.events.helpers import event_url

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def iso(delta: timedelta) -> str:
    return (timezone.now() + delta).isoformat()


@pytest.mark.srs("FR-CNT-6", "FR-CNT-7")
def test_an_admin_creates_a_draft_a_scheduled_and_a_live_announcement_and_every_field_round_trips():
    """FR-CNT-6, 7; AN-2, AN-3. Mutation caught: a field the route drops, or a state derived wrongly."""
    client = admin_client()
    draft = create(client, title="  Draft notice  ", body="Line one.\n\nLine two.", severity="URGENT")
    assert draft.status_code == 201, draft.content
    body = draft.json()["announcement"]
    assert body["state"] == "DRAFT" and body["version"] == 1 and body["id"].startswith("AN-")
    assert body["title"] == "Draft notice" and body["body"] == "Line one.\n\nLine two."
    assert body["severity"] == "URGENT" and body["is_pinned"] is False and body["email"] is None
    assert body["published_at"] is None and body["expires_at"] is None and body["event"] is None
    assert "email_warning" not in draft.json()
    assert send(client, "GET", url(body)).json()["announcement"] == body

    soon = create(
        client, published_at=iso(timedelta(days=2)), expires_at=iso(timedelta(days=5)), is_pinned=True
    )
    assert soon.json()["announcement"]["state"] == "SCHEDULED"
    live = create(client, published_at=iso(-timedelta(hours=3)))
    live_body = live.json()["announcement"]
    assert live_body["state"] == "LIVE"
    # No back-dating (AN-19): a past publication time is stored as now.
    stored = Announcement.objects.get(ref=live_body["id"])
    assert timezone.now() - stored.published_at < timedelta(minutes=1)
    assert stored.version == 1 and stored.created_by == stored.updated_by


@pytest.mark.srs("FR-CNT-6")
def test_the_state_is_derived_at_the_boundaries():
    """AN-3. Mutation caught: `<` for `<=`, or an expiry that is not exclusive."""
    now = timezone.now()
    live = make_announcement(published_at=now, expires_at=now + timedelta(hours=1))
    assert derive_state(live, now) == "LIVE"
    assert derive_state(live, now - timedelta(microseconds=1)) == "SCHEDULED"
    assert derive_state(live, now + timedelta(hours=1)) == "EXPIRED"
    assert derive_state(live, now + timedelta(hours=1, microseconds=-1)) == "LIVE"
    assert derive_state(make_announcement(published_at=None), now) == "DRAFT"
    assert derive_state(make_announcement(unpublished=True), now) == "UNPUBLISHED"


@pytest.mark.srs("FR-CNT-6", "FR-CNT-10")
def test_an_edit_changes_fields_bumps_the_version_and_a_stale_version_is_409():
    client = admin_client()
    row = create(client, severity="INFO").json()["announcement"]
    edited = send(
        client,
        "PATCH",
        url(row),
        {"version": 1, "title": "New title", "severity": "URGENT", "is_pinned": True},
    )
    assert edited.status_code == 200, edited.content
    body = edited.json()["announcement"]
    assert (body["title"], body["severity"], body["is_pinned"], body["version"]) == (
        "New title",
        "URGENT",
        True,
        2,
    )
    stale = refused(send(client, "PATCH", url(row), {"version": 1, "title": "Other"}), 409)
    assert "version" in stale["errors"]
    assert Announcement.objects.get(ref=row["id"]).title == "New title"
    nothing = refused(send(client, "PATCH", url(row), {"version": 2, "title": "New title"}))
    assert nothing["message"] == "The request changes nothing."
    changed = audit_rows("content.announcement_changed", row["id"]).get()
    assert changed.metadata == {"fields": ["is_pinned", "severity", "title"], "email_dispatched": False}


@pytest.mark.srs("FR-CNT-6")
def test_publishing_a_draft_audits_a_publication_and_a_live_row_keeps_its_publication_time():
    """AN-3: a LIVE announcement cannot return to a draft or be moved."""
    client = admin_client()
    row = create(client).json()["announcement"]
    published = send(client, "PATCH", url(row), {"version": 1, "published_at": iso(timedelta(0))})
    assert published.json()["announcement"]["state"] == "LIVE"
    pub = audit_rows("content.announcement_published", row["id"]).get()
    assert pub.metadata["scheduled"] is False
    live = published.json()["announcement"]
    errors = refused(send(client, "PATCH", url(live), {"version": 2, "published_at": None}), 409)["errors"]
    assert "published_at" in errors
    errors = refused(
        send(client, "PATCH", url(live), {"version": 2, "published_at": iso(timedelta(days=1))}), 409
    )["errors"]
    assert "published_at" in errors
    # Re-sending the stored value is no change, so the other field changes alone.
    again = send(
        client, "PATCH", url(live), {"version": 2, "published_at": live["published_at"], "title": "Same time"}
    )
    assert again.status_code == 200, again.content
    assert audit_rows("content.announcement_published", row["id"]).count() == 1
    # A scheduled one may go back to a draft or move.
    scheduled = create(client, published_at=iso(timedelta(days=3))).json()["announcement"]
    back = send(client, "PATCH", url(scheduled), {"version": 1, "published_at": None})
    assert back.json()["announcement"]["state"] == "DRAFT"


@pytest.mark.srs("FR-CNT-7")
def test_times_are_bounded():
    """AN-19. Mutation caught: any bound missing."""
    client = admin_client()
    errors = refused(create(client, published_at=iso(timedelta(days=91))))["errors"]
    assert "published_at" in errors
    assert create(client, published_at=iso(timedelta(days=89))).status_code == 201
    errors = refused(create(client, published_at=iso(timedelta(days=1)), expires_at=iso(timedelta(hours=2))))[
        "errors"
    ]
    assert "expires_at" in errors  # before the publication time
    errors = refused(create(client, expires_at=iso(-timedelta(hours=1))))["errors"]
    assert "expires_at" in errors  # a draft's expiry must be in the future
    errors = refused(create(client, published_at=iso(timedelta(0)), expires_at=iso(timedelta(days=181))))[
        "errors"
    ]
    assert "expires_at" in errors
    assert (
        create(client, published_at=iso(timedelta(0)), expires_at=iso(timedelta(days=179))).status_code == 201
    )


@pytest.mark.srs("FR-CNT-7")
def test_the_caps_on_open_and_pinned_announcements():
    """AN-19. 200 non-terminal announcements, 10 pinned at once. Mutation caught: either cap missing, or a
    terminal row still counted."""
    client = admin_client()
    for _ in range(10):
        make_announcement(pinned=True)
    errors = refused(create(client, is_pinned=True), 409)["errors"]
    assert "is_pinned" in errors
    make_announcement(pinned=True, unpublished=True)  # terminal rows do not count
    refused(create(client, is_pinned=True), 409)
    row = create(client).json()["announcement"]  # not pinned: fine
    refused(send(client, "PATCH", url(row), {"version": 1, "is_pinned": True}), 409)


@pytest.mark.srs("FR-CNT-7")
def test_at_most_200_announcements_that_are_not_unpublished():
    client = admin_client()
    admin = make_announcement().created_by
    Announcement.objects.bulk_create(
        [
            Announcement(
                ref=new_ref(),
                title="Filler notice",
                body="x",
                severity="INFO",
                is_pinned=False,
                email_dispatch=False,
                created_by=admin,
                updated_by=admin,
                version=1,
            )
            for i in range(199)
        ]
    )
    assert Announcement.objects.filter(unpublished_at__isnull=True).count() == 200
    errors = refused(create(client), 409)["errors"]
    assert "announcement" in errors


@pytest.mark.srs("FR-CNT-8", "FR-CNT-10")
def test_email_needs_the_acknowledgement_and_an_event_scope_refuses_it():
    """AN-7, AN-8. Mutation caught: the acknowledgement not required, or email accepted on an event."""
    client = admin_client()
    errors = refused(create(client, email_dispatch=True))["errors"]
    assert "acknowledge_email_irrevocable" in errors
    errors = refused(create(client, email_dispatch=True, acknowledge_email_irrevocable=False))["errors"]
    assert "acknowledge_email_irrevocable" in errors
    ok = create(client, email_dispatch=True, acknowledge_email_irrevocable=True)
    assert ok.status_code == 201, ok.content
    payload = ok.json()
    assert payload["announcement"]["email_dispatch"] is True
    assert "cannot be recalled" in payload["email_warning"]
    stored = Announcement.objects.get(ref=payload["announcement"]["id"])
    assert stored.email_acknowledged_at is not None
    assert payload["announcement"]["email"]["state"] == "WAITING"


@pytest.mark.srs("FR-CNT-8", "FR-CNT-9")
def test_email_on_an_event_scoped_announcement_is_accepted_when_provider_is_registered_and_refused_without_one(
    event, monkeypatch
):
    from apps.content import audiences

    client = admin_client()
    ok = create(client, event_id=event.pk, email_dispatch=True, acknowledge_email_irrevocable=True)
    assert ok.status_code == 201, ok.content
    row = ok.json()["announcement"]
    assert row["event"]["id"] == event.pk and row["event"]["slug"] == event.slug
    assert row["email_dispatch"] is True
    assert row["email"]["audience"] == "EVENT_CONFIRMED"

    monkeypatch.setattr(audiences, "_provider", None)
    errors = refused(
        create(client, event_id=event.pk, email_dispatch=True, acknowledge_email_irrevocable=True)
    )["errors"]
    assert errors["email_dispatch"] == "Email for event announcements is not available."

    plain = create(client, event_id=event.pk).json()["announcement"]
    errors = refused(
        send(
            client,
            "PATCH",
            url(plain),
            {"version": 1, "email_dispatch": True, "acknowledge_email_irrevocable": True},
        )
    )["errors"]
    assert errors["email_dispatch"] == "Email for event announcements is not available."


@pytest.mark.srs("FR-CNT-7")
def test_the_event_must_exist_and_not_be_archived(event, event_client):
    client = event_client
    assert "event_id" in refused(create(client, event_id=999_999))["errors"]
    archived = send(
        client, "POST", event_url(event.pk, "/archive"), {"version": event.version, "reason": "Withdrawn"}
    )
    assert archived.status_code == 200, archived.content
    assert "event_id" in refused(create(client, event_id=event.pk))["errors"]


@pytest.mark.srs("FR-CNT-8")
def test_email_cannot_change_once_the_dispatch_exists_and_an_edit_then_carries_the_notice():
    """AN-7, AN-13. Mutation caught: a switch that still changes after the email started."""
    client = admin_client()
    row = create(client, email_dispatch=True, acknowledge_email_irrevocable=True).json()["announcement"]
    stored = Announcement.objects.get(ref=row["id"])
    make_dispatch(stored)
    errors = refused(send(client, "PATCH", url(row), {"version": 1, "email_dispatch": False}), 409)["errors"]
    assert "email_dispatch" in errors
    edited = send(client, "PATCH", url(row), {"version": 1, "title": "Edited after sending"})
    assert edited.status_code == 200, edited.content
    assert edited.json()["email_notice"] == "Emails already sent or queued keep the earlier text."
    assert AnnouncementDispatch.objects.get().title == stored.title  # the snapshot did not change
    assert audit_rows("content.announcement_changed", row["id"]).get().metadata["email_dispatched"] is True


@pytest.mark.srs("FR-CNT-10", "AT-CNT-03")
def test_unpublish_is_terminal_idempotent_and_audited_with_its_reason():
    """AN-3. Mutation caught: an unpublished row that still edits, a missing reason, or no replay."""
    client = admin_client()
    row = create(client, published_at=iso(timedelta(0))).json()["announcement"]
    refused(send(client, "POST", url(row, "/unpublish"), {"version": 1}))  # reason required
    refused(send(client, "POST", url(row, "/unpublish"), {"version": 1, "reason": "   "}))
    refused(send(client, "POST", url(row, "/unpublish"), {"version": 7, "reason": "Wrong"}), 409)
    done = send(client, "POST", url(row, "/unpublish"), {"version": 1, "reason": "Posted by mistake"})
    assert done.status_code == 200, done.content
    body = done.json()
    assert body["replayed"] is False and body["announcement"]["state"] == "UNPUBLISHED"
    assert body["announcement"]["unpublish_reason"] == "Posted by mistake" and "email_notice" not in body
    entry = audit_rows("content.announcement_unpublished", row["id"]).get()
    assert entry.reason == "Posted by mistake"
    assert entry.metadata == {"emails_sent": 0, "emails_cancelled": 0, "emails_in_flight": 0}
    # Terminal: every edit is refused, and a replay is a 200 with no second audit row.
    errors = refused(send(client, "PATCH", url(row), {"version": 2, "title": "Back again"}), 409)["errors"]
    assert errors["announcement"] == "This announcement was unpublished."
    replay = send(client, "POST", url(row, "/unpublish"), {"version": 1, "reason": "Again"})
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert audit_rows("content.announcement_unpublished", row["id"]).count() == 1


@pytest.mark.srs("FR-CNT-10")
def test_a_draft_cannot_be_unpublished():
    client = admin_client()
    row = create(client).json()["announcement"]
    errors = refused(send(client, "POST", url(row, "/unpublish"), {"version": 1, "reason": "No"}), 409)[
        "errors"
    ]
    assert "announcement" in errors


@pytest.mark.srs("FR-CNT-6")
def test_the_list_filters_by_state_severity_and_event(event):
    client = admin_client()
    make_announcement(published_at=None)
    make_announcement(published_at=timezone.now() + timedelta(days=1))
    live = make_announcement(severity="URGENT", event=event)
    make_announcement(
        published_at=timezone.now() - timedelta(days=2), expires_at=timezone.now() - timedelta(days=1)
    )
    make_announcement(unpublished=True)

    def listed(query: str) -> list[str]:
        response = client.get(f"{ADMIN_URL}?{query}")
        assert response.status_code == 200, response.content
        return [row["state"] for row in response.json()["results"]]

    assert sorted(listed("")) == ["DRAFT", "EXPIRED", "LIVE", "SCHEDULED", "UNPUBLISHED"]
    for state in ("DRAFT", "SCHEDULED", "LIVE", "EXPIRED", "UNPUBLISHED"):
        assert listed(f"state={state}") == [state]
    assert listed("severity=URGENT") == ["LIVE"]
    response = client.get(f"{ADMIN_URL}?event_id={event.pk}")
    assert [r["id"] for r in response.json()["results"]] == [live.ref]
    for bad in ("state=live", "severity=x", "event_id=0", "event_id=abc", "state=%00"):
        refused(client.get(f"{ADMIN_URL}?{bad}"))
