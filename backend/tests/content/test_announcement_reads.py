# ruff: noqa: E501, S101  (test assertions)
"""The public list, the dashboard feed and the Admin shapes (4.7b1 plan 8; AN-4, AN-5, AN-16; FR-CNT-8)."""

from __future__ import annotations

import json
import time
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import AccountState
from apps.content.models import DispatchState
from apps.notifications.models import EmailLog, NotificationPreference
from tests.content.announcement_helpers import (
    ADMIN_URL,
    DASHBOARD_URL,
    PUBLIC_URL,
    admin_client,
    client_for,
    make_account,
    make_announcement,
    make_dispatch,
    refused,
    url,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

PUBLIC_KEYS = {"id", "title", "body", "severity", "event", "published_at", "expires_at", "is_pinned"}


def public_ids(query: str = "") -> list[str]:
    response = Client().get(f"{PUBLIC_URL}{'?' + query if query else ''}")
    assert response.status_code == 200, response.content
    return [row["id"] for row in response.json()["results"]]


@pytest.mark.srs("FR-CNT-8", "AT-CNT-01")
def test_the_public_list_has_only_active_announcements_pinned_first_then_newest():
    """AN-4. Mutation caught: a draft, scheduled, expired or unpublished row shown, or a wrong order."""
    now = timezone.now()
    older = make_announcement(published_at=now - timedelta(hours=5))
    newer = make_announcement(published_at=now - timedelta(hours=1))
    pinned = make_announcement(published_at=now - timedelta(hours=9), pinned=True)
    make_announcement(published_at=None)
    make_announcement(published_at=now + timedelta(hours=1))
    make_announcement(published_at=now - timedelta(days=2), expires_at=now - timedelta(seconds=1))
    make_announcement(unpublished=True)
    assert public_ids() == [pinned.ref, newer.ref, older.ref]


@pytest.mark.srs("FR-CNT-8")
def test_the_public_payload_has_exactly_the_documented_keys_and_no_internal_id():
    make_announcement(title="Gate change", body="Use **Gate 2**.", severity="URGENT", pinned=True)
    response = Client().get(PUBLIC_URL)
    body = response.json()
    assert body["ok"] is True and body["count"] == 1 and body["next"] is None
    (row,) = body["results"]
    assert set(row) == PUBLIC_KEYS
    assert (row["title"], row["body"], row["severity"], row["is_pinned"], row["event"]) == (
        "Gate change",
        "Use **Gate 2**.",
        "URGENT",
        True,
        None,
    )
    assert row["id"].startswith("AN-") and row["expires_at"] is None
    assert row["published_at"].endswith("+05:30")
    text = response.content.decode()
    for secret in ("version", "created_by", "email_dispatch", "unpublish"):
        assert secret not in text


@pytest.mark.srs("FR-CNT-8", "NFR-API-1")
def test_the_public_list_has_an_etag_answers_304_and_changes_when_an_announcement_expires():
    now = timezone.now()
    make_announcement(published_at=now - timedelta(days=1), expires_at=now + timedelta(seconds=2))
    first = Client().get(PUBLIC_URL)
    etag = first["ETag"]
    assert first["Cache-Control"] == "no-cache"
    assert Client().get(PUBLIC_URL, HTTP_IF_NONE_MATCH=etag).status_code == 304
    # An expiry needs no invalidation: the next read is exact to the request.
    time.sleep(2.2)
    again = Client().get(PUBLIC_URL, HTTP_IF_NONE_MATCH=etag)
    assert again.status_code == 200 and again.json()["results"] == []


@pytest.mark.srs("FR-CNT-8")
def test_an_event_scoped_announcement_is_hidden_while_its_event_is_not_public(event, public_event):
    """AN-5. Mutation caught: the event-visibility rule dropped (N-4): an unannounced event would leak."""
    hidden = make_announcement(event=event)
    shown = make_announcement(event=public_event)
    assert public_ids() == [shown.ref] or set(public_ids()) == {shown.ref}
    assert hidden.ref not in public_ids()
    assert public_ids(f"event={public_event.slug}") == [shown.ref]
    assert public_ids(f"event={event.slug}") == []  # a hidden slug gives nothing
    assert public_ids("event=no-such-event") == []
    row = Client().get(PUBLIC_URL).json()["results"][0]
    assert row["event"] == {"slug": public_event.slug, "title": public_event.title}
    assert event.slug not in Client().get(PUBLIC_URL).content.decode()


@pytest.mark.srs("FR-CNT-7")
def test_the_public_filters_are_checked_before_any_query():
    for bad in (
        "event=Bad%20Slug",
        "event=%00",
        "event=" + "a" * 81,
        "severity=urgent",
        "severity=%00",
        "event=",
    ):
        response = Client().get(f"{PUBLIC_URL}?{bad}")
        assert response.status_code == 400, (bad, response.content)
        assert response.json()["code"] == "VALIDATION_FAILED"
    make_announcement(severity="URGENT")
    make_announcement(severity="INFO")
    assert len(public_ids("severity=URGENT")) == 1


@pytest.mark.srs("FR-CNT-8")
def test_the_public_list_is_paged_at_50_with_a_maximum_of_200():
    for _ in range(3):
        make_announcement()
    page = Client().get(f"{PUBLIC_URL}?page_size=2").json()
    assert (page["count"], len(page["results"])) == (3, 2) and page["next"] is not None
    assert len(Client().get(f"{PUBLIC_URL}?page_size=2&page=2").json()["results"]) == 1
    assert Client().get(f"{PUBLIC_URL}?page=9").status_code == 404
    from apps.content.announcement_public import AnnouncementPagination

    assert (AnnouncementPagination.page_size, AnnouncementPagination.max_page_size) == (50, 200)


@pytest.mark.srs("FR-CNT-8", "AT-CNT-01")
def test_the_dashboard_feed_is_the_same_set_with_the_callers_own_email_status():
    """AN-16. Mutation caught: another participant's status, a wrong status, or a cacheable feed."""
    me = make_account(role="PARTICIPANT")
    other = make_account(role="PARTICIPANT")
    plain = make_announcement()
    waiting = make_announcement(email=True)  # no dispatch yet
    sent_row = make_announcement(email=True)
    sent_dispatch = make_dispatch(sent_row)
    failed_row = make_announcement(email=True)
    failed_dispatch = make_dispatch(failed_row)
    suppressed_row = make_announcement(email=True)
    suppressed_dispatch = make_dispatch(suppressed_row)
    pending_row = make_announcement(email=True)
    pending_dispatch = make_dispatch(pending_row, state=DispatchState.FANNING_OUT)

    def mail(account, dispatch, state):
        EmailLog.objects.create(
            recipient=account.email,
            template="announcement",
            trigger="t",
            account=account,
            correlation_id=dispatch.correlation_id,
            state=state,
        )

    mail(me, sent_dispatch, "SENT")
    mail(other, sent_dispatch, "SENT")
    mail(me, failed_dispatch, "FAILED")
    mail(me, pending_dispatch, "PENDING")
    NotificationPreference.objects.create(account=me, announcement_email=False)
    assert suppressed_dispatch.pk  # no row for me, and I have opted out
    client = client_for(me)
    response = client.get(DASHBOARD_URL)
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "private, no-store"
    status = {row["id"]: row["email"] for row in response.json()["results"]}
    assert status == {
        plain.ref: None,
        waiting.ref: "PENDING",
        sent_row.ref: "SENT",
        failed_row.ref: "NOT_SENT",
        suppressed_row.ref: "SUPPRESSED",
        pending_row.ref: "PENDING",
    }
    for row in response.json()["results"]:
        assert set(row) == PUBLIC_KEYS | {"email", "for_my_events"}
        assert row["for_my_events"] is False
    # The other participant sees their own status, not mine.
    theirs = {r["id"]: r["email"] for r in client_for(other).get(DASHBOARD_URL).json()["results"]}
    assert theirs[sent_row.ref] == "SENT" and theirs[failed_row.ref] == "NOT_SENT"


@pytest.mark.srs("FR-CNT-8")
def test_the_admin_shapes_carry_the_state_the_email_counts_and_the_version():
    client = admin_client()
    row = make_announcement(email=True, severity="URGENT")
    dispatch = make_dispatch(row)
    for state, error in (("SENT", ""), ("PENDING", ""), ("FAILED", "SMTPException"), ("FAILED", "cancelled")):
        person = make_account(role="PARTICIPANT")
        EmailLog.objects.create(
            recipient=person.email,
            template="announcement",
            trigger="t",
            account=person,
            correlation_id=dispatch.correlation_id,
            state=state,
            last_error=error,
        )
    type(dispatch).objects.filter(pk=dispatch.pk).update(queued_count=4, suppressed_count=1)
    body = client.get(url(row.ref)).json()["announcement"]
    assert set(body) == PUBLIC_KEYS | {
        "state",
        "email_dispatch",
        "email",
        "created_by",
        "created_at",
        "updated_at",
        "unpublished_at",
        "unpublish_reason",
        "version",
    }
    assert body["state"] == "LIVE" and body["version"] == 1 and body["email_dispatch"] is True
    email = body["email"]
    assert email["state"] == "QUEUED" and email["recipients"] == 4 and email["suppressed"] == 1
    assert (email["sent"], email["pending"], email["failed"], email["cancelled"]) == (1, 1, 1, 1)
    assert email["rate_per_minute"] == 60 and email["started_at"] and email["fanned_out_at"]
    assert body["created_by"] == {"name": row.created_by.full_name}
    listed = client.get(ADMIN_URL).json()
    assert listed["count"] == 1 and listed["results"][0] == body


@pytest.mark.srs("FR-CNT-11")
def test_the_deliveries_route_lists_each_recipient_with_the_outcome_and_an_error_type_only():
    client = admin_client()
    row = make_announcement(email=True)
    dispatch = make_dispatch(row)
    people = [make_account(role="PARTICIPANT") for _ in range(3)]
    for person, state, error in zip(
        people, ("SENT", "FAILED", "PENDING"), ("", "SMTPException", ""), strict=True
    ):
        EmailLog.objects.create(
            recipient=person.email,
            template="announcement",
            trigger="t",
            account=person,
            correlation_id=dispatch.correlation_id,
            state=state,
            last_error=error,
            attempts=1 if state != "PENDING" else 0,
        )
    page = client.get(url(row.ref, "/deliveries")).json()
    assert page["count"] == 3
    first = page["results"][0]
    assert set(first) == {"recipient", "state", "attempts", "last_error", "sent_at", "next_attempt_at"}
    assert set(first["recipient"]) == {"full_name", "unique_user_id", "email"}
    failed = client.get(url(row.ref, "/deliveries") + "?state=FAILED").json()["results"]
    assert [r["last_error"] for r in failed] == ["SMTPException"]
    refused(client.get(url(row.ref, "/deliveries") + "?state=nope"))
    assert client.get(url("AN-ZZZZZZZZ", "/deliveries")).status_code == 404
    for malformed in ("AN-1", "an-7k2m9qxa", "AN-7K2M9QXI", "AN-%00"):
        assert client.get(f"{ADMIN_URL}/{malformed}").status_code == 404, malformed
    assert json.loads(client.get(url(make_announcement().ref, "/deliveries")).content)["count"] == 0


def test_a_participant_who_is_not_active_cannot_read_the_feed():
    pending = make_account(role="PARTICIPANT")
    type(pending).objects.filter(pk=pending.pk).update(state=AccountState.SUSPENDED)
    assert client_for(pending).get(DASHBOARD_URL).status_code in (401, 403)
