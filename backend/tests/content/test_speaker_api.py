# ruff: noqa: S101  (test assertions)
"""The speaker Admin API: `/api/admin/speakers` (FR-CNT-21, FR-CNT-22; plan §6.1, CS-12, CS-14, CS-20)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.content.models import Speaker
from tests.content.content_helpers import (
    SPEAKERS,
    admin_client,
    audit_rows,
    client_for,
    make_account,
    new_speaker,
    patch,
    refused,
    send,
)
from tests.events.helpers import advance, create_event, event_url, ready_fields

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def url(row: dict) -> str:
    return f"{SPEAKERS}/{row['id']}"


def archive(client, event: dict) -> dict:
    response = send(
        client,
        "POST",
        event_url(event["id"], "/archive"),
        {"version": event["version"], "reason": "Withdrawn"},
    )
    assert response.status_code == 200, response.content
    return response.json()["event"]


@pytest.mark.srs("FR-CNT-21", "FR-CNT-22")
def test_an_admin_manages_a_speaker_or_judge_with_every_field_and_an_event_link():
    """FR-CNT-21: name, title, organisation, biography, photo (own test), event or session, session time and
    display order, with a `kind` (CS-12). FR-CNT-22: the record may link to an event. A new record is a draft.

    Mutation caught: a field the route drops, `kind` not required, or `is_active` defaulting to true."""
    client = admin_client()
    event = create_event(client, **ready_fields())
    speaker = new_speaker(
        client,
        kind="JUDGE",
        name="Dr Asha Rao",
        title="Professor",
        organisation="NMIMS",
        biography="Works on **robotics**. See [her page](https://example.org/asha).",
        event_id=event["id"],
        session_title="Judging panel",
        session_time="2027-02-18T10:30:00+05:30",
        display_order=4,
    )
    assert speaker["kind"] == "JUDGE" and speaker["is_active"] is False and speaker["photo"] is None
    assert speaker["event"] == {
        "id": event["id"],
        "slug": event["slug"],
        "title": event["title"],
        "archived": False,
    }
    assert (
        speaker["session_time"] == "2027-02-18T10:30:00+05:30" and speaker["session_title"] == "Judging panel"
    )
    assert send(client, "GET", url(speaker)).json()["speaker"] == speaker

    edited = patch(
        client, url(speaker), speaker, is_active=True, event_id=None, session_time=None, kind="SPEAKER"
    )
    assert edited.status_code == 200, edited.content
    body = edited.json()["speaker"]
    assert (body["is_active"], body["event"], body["session_time"], body["kind"]) == (
        True,
        None,
        None,
        "SPEAKER",
    )
    gone = send(client, "DELETE", url(body), {"version": 2, "reason": "Withdrew from the festival"})
    assert gone.status_code == 200 and not Speaker.objects.exists()


@pytest.mark.parametrize(
    ("fields", "key"),
    [
        ({"name": "A"}, "kind"),
        ({"kind": "SPEAKER"}, "name"),
        ({"kind": "GUEST", "name": "A"}, "kind"),
        ({"kind": "speaker", "name": "A"}, "kind"),
        ({"kind": "SPEAKER", "name": "A", "event_id": 999999}, "event_id"),
        ({"kind": "SPEAKER", "name": "A", "event_id": True}, "event_id"),
        ({"kind": "SPEAKER", "name": "A", "event_id": "1"}, "event_id"),
        ({"kind": "SPEAKER", "name": "A", "session_time": "2027-02-18T10:30:00"}, "session_time"),
        ({"kind": "SPEAKER", "name": "A", "session_time": "tomorrow"}, "session_time"),
        ({"kind": "SPEAKER", "name": "A", "title": "x" * 201}, "title"),
        ({"kind": "SPEAKER", "name": "A", "organisation": "x" * 201}, "organisation"),
        ({"kind": "SPEAKER", "name": "A", "session_title": "x" * 201}, "session_title"),
        ({"kind": "SPEAKER", "name": "A", "biography": "x" * 5001}, "biography"),
        ({"kind": "SPEAKER", "name": "A", "biography": "see [x](javascript:alert(1))"}, "biography"),
        ({"kind": "SPEAKER", "name": "A", "biography": "![pic](https://example.org/a.png)"}, "biography"),
        ({"kind": "SPEAKER", "name": "A", "display_order": -1}, "display_order"),
        ({"kind": "SPEAKER", "name": "A", "is_active": 1}, "is_active"),
        ({"kind": "SPEAKER", "name": "A", "email": "a@example.org"}, "email"),
        ({"kind": "SPEAKER", "name": "A", "photo": "x"}, "photo"),
    ],
)
def test_a_refused_value_names_its_field_and_writes_nothing(fields, key):
    client = admin_client()
    body = refused(send(client, "POST", SPEAKERS, fields))
    assert key in body["errors"], body
    assert not Speaker.objects.exists()
    assert not audit_rows(AuditAction.SPEAKER_CHANGED).exists()


@pytest.mark.srs("FR-CNT-22", scope="infrastructure")
def test_an_archived_event_is_not_newly_selectable_but_a_link_made_before_it_was_archived_is_kept():
    """CS-12 (§8): the check is on a NEWLY chosen event. Mutation caught: no archived check on create, or a
    check on every edit (a later edit of the biography would be refused once the event was archived)."""
    client = admin_client()
    event = create_event(client)
    other = archive(client, create_event(client))
    refusal = refused(
        send(client, "POST", SPEAKERS, {"kind": "SPEAKER", "name": "A", "event_id": other["id"]})
    )
    assert refusal["errors"] == {"event_id": "This event is archived. Choose another."}
    speaker = new_speaker(client, event_id=event["id"])
    archive(client, event)
    edited = patch(client, url(speaker), speaker, biography="Still linked.")
    assert edited.status_code == 200 and edited.json()["speaker"]["event"]["archived"] is True
    moved = refused(patch(client, url(speaker), edited.json()["speaker"], event_id=other["id"]))
    assert moved["errors"] == {"event_id": "This event is archived. Choose another."}


def test_the_list_filters_by_kind_event_active_flag_and_search():
    client = admin_client()
    event = create_event(client)
    judge = new_speaker(
        client, kind="JUDGE", name="Judy Judge", event_id=event["id"], organisation="Acme Labs"
    )
    speaker = new_speaker(client, kind="SPEAKER", name="Sam Speaker")
    patch(client, url(speaker), speaker, is_active=True)

    def names(query: str) -> list[str]:
        response = send(client, "GET", f"{SPEAKERS}?{query}")
        assert response.status_code == 200, response.content
        return sorted(row["name"] for row in response.json()["results"])

    assert names("") == ["Judy Judge", "Sam Speaker"]
    assert names("kind=JUDGE") == ["Judy Judge"] and names("kind=SPEAKER") == ["Sam Speaker"]
    assert names(f"event={event['id']}") == ["Judy Judge"] and names("active=true") == ["Sam Speaker"]
    assert names("q=acme") == ["Judy Judge"] and names("q=sam") == ["Sam Speaker"]
    for bad in ("kind=GUEST", "event=x", "active=1", "q=" + "x" * 101):
        assert send(client, "GET", f"{SPEAKERS}?{bad}").status_code == 400, bad
    assert judge["name"] == "Judy Judge"


def test_a_stale_version_is_a_409_and_a_delete_needs_a_reason():
    client = admin_client()
    speaker = new_speaker(client)
    assert patch(client, url(speaker), speaker, name="Renamed").status_code == 200
    assert refused(patch(client, url(speaker), speaker, name="Again"), 409)["errors"] == {
        "version": "The current version is 2."
    }
    assert refused(send(client, "DELETE", url(speaker), {"version": 2}))["errors"] == {
        "reason": "A reason is required to delete a speaker."
    }
    assert Speaker.objects.count() == 1


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("role", Role.values)
def test_only_an_admin_reaches_the_speaker_routes(role):
    speaker = new_speaker(admin_client())
    client = client_for(make_account(role))
    if role == Role.ADMIN:
        assert send(client, "GET", SPEAKERS).status_code == 200
        return
    for method, path, body in (
        ("GET", SPEAKERS, None),
        ("POST", SPEAKERS, {"kind": "SPEAKER", "name": "X"}),
        ("GET", url(speaker), None),
        ("PATCH", url(speaker), {"version": 1, "name": "Y"}),
        ("DELETE", url(speaker), {"version": 1, "reason": "x"}),
    ):
        response = send(client, method, path, body)
        assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN", (method, path)
    assert Speaker.objects.count() == 1


def test_advancing_the_event_does_not_touch_the_speaker_record():
    """A control for `test_public_speakers.py`: publishing an event changes what the PUBLIC sees, not the
    row."""
    client = admin_client()
    event = create_event(client, **ready_fields())
    speaker = new_speaker(client, event_id=event["id"])
    advance(client, event, "PUBLISHED")
    assert send(client, "GET", url(speaker)).json()["speaker"]["version"] == 1
