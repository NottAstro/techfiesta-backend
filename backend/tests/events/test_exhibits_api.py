# ruff: noqa: S101  (test assertions)
"""Parent exhibits: create, edit, archive, restore (SRS FR-CFG-2, FR-CFG-3, FR-DATA-21; plan §3.1, §6.1; E-2,
E-15, E-21, C 4.3-3)."""

from __future__ import annotations

import pytest

from apps.audit.actions import AuditAction
from apps.events import slugs
from apps.events.models import ParentExhibit
from tests.events.helpers import (
    EXHIBITS,
    admin_client,
    advance,
    create_event,
    event_url,
    exhibit,
    ready_fields,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def exhibit_url(pk: int, suffix: str = "") -> str:
    return f"{EXHIBITS}/{pk}{suffix}"


def patch(client, body: dict, **fields):
    return send(client, "PATCH", exhibit_url(body["id"]), {"version": body["version"], **fields})


def flip(client, body: dict, verb: str, reason="Because"):
    return send(
        client, "POST", exhibit_url(body["id"], f"/{verb}"), {"version": body["version"], "reason": reason}
    )


def exhibit_audits(pk: int):
    from apps.audit.models import AuditLog

    return AuditLog.objects.filter(action=AuditAction.EXHIBIT_CHANGED, target_id=str(pk)).order_by("id")


@pytest.mark.srs("FR-CFG-3", scope="infrastructure")
def test_an_admin_creates_reads_lists_and_edits_an_exhibit_and_each_change_is_audited():
    client = admin_client()
    made = exhibit(client, description="# About\n\nMarkdown", display_order=3)
    assert (made["version"], made["archived_at"], made["event_count"], made["display_order"]) == (
        1,
        None,
        0,
        3,
    )
    assert set(made) == {
        "id", "title", "slug", "description", "display_order", "version", "archived_at", "event_count",
        "created_at", "updated_at",
    }  # fmt: skip
    assert client.get(exhibit_url(made["id"])).json()["exhibit"] == made
    edited = patch(client, made, title="Renamed", display_order=1).json()["exhibit"]
    assert (edited["title"], edited["version"], edited["display_order"]) == ("Renamed", 2, 1)
    operations = [row.metadata["operation"] for row in exhibit_audits(made["id"])]
    assert operations == ["create", "update"]
    update = exhibit_audits(made["id"]).last().metadata["changes"]
    assert {c["field"] for c in update} == {"title", "display_order"}
    listed = client.get(EXHIBITS).json()
    assert listed["count"] == 1 and listed["results"][0]["id"] == made["id"]


@pytest.mark.parametrize(
    ("fields", "path"),
    [
        ({"slug": "Bad Slug"}, "slug"),
        ({"slug": ""}, "slug"),
        ({"title": ""}, "title"),
        ({"title": "x" * 201}, "title"),
        ({"description": "x" * 10_001}, "description"),
        ({"display_order": -1}, "display_order"),
        ({"display_order": 100_001}, "display_order"),
        ({"display_order": "1"}, "display_order"),
        ({"hook": "x"}, "hook"),
    ],
)
def test_section_9_exhibit_refusals_name_the_payload_path(fields, path):
    client = admin_client()
    body = {"title": "T", "slug": "t-exhibit", **fields}
    assert path in refused(send(client, "POST", EXHIBITS, body))["errors"]


def test_an_exhibit_slug_is_unique_and_title_and_slug_are_required():
    client = admin_client()
    exhibit(client, slug="shared-slug")
    errors = refused(send(client, "POST", EXHIBITS, {"title": "Other", "slug": "shared-slug"}))["errors"]
    assert errors == {"slug": slugs.SLUG_TAKEN}
    assert refused(send(client, "POST", EXHIBITS, {}))["errors"] == {
        "title": "This field is required.",
        "slug": "This field is required.",
    }


def test_an_exhibit_edit_needs_the_version_refuses_a_stale_one_and_a_no_op():
    client = admin_client()
    made = exhibit(client)
    missing = refused(send(client, "PATCH", exhibit_url(made["id"]), {"title": "x"}))
    assert missing["errors"] == {"version": "This field is required."}
    patch(client, made, title="One")
    assert refused(patch(client, made, title="Two"), status=409)["errors"] == {
        "version": "The current version is 2."
    }
    fresh = client.get(exhibit_url(made["id"])).json()["exhibit"]
    nothing = refused(patch(client, fresh, title="One"))
    assert (nothing["message"], nothing["errors"]) == ("The request changes nothing.", {})
    refused(send(client, "GET", exhibit_url(999_999)), status=404, code="NOT_FOUND")


@pytest.mark.srs("FR-DATA-21", scope="infrastructure")
def test_an_exhibit_with_live_events_cannot_be_archived_and_archives_once_they_are_gone():
    """C 4.3-3. Mutation caught: archive without reading the exhibit's live events after the lock."""
    client = admin_client()
    parent = exhibit(client)
    event = create_event(client, exhibit_id=parent["id"])
    assert client.get(exhibit_url(parent["id"])).json()["exhibit"]["event_count"] == 1
    errors = refused(flip(client, parent, "archive"))["errors"]
    assert "still has 1 event" in errors["events"]
    send(client, "POST", event_url(event["id"], "/archive"), {"version": 1, "reason": "Gone"})
    assert flip(client, parent, "archive").status_code == 200
    stored = ParentExhibit.objects.get(pk=parent["id"])
    assert stored.archived_at is not None and stored.archived_by is not None and stored.version == 2


@pytest.mark.srs("FR-DATA-21", scope="infrastructure")
def test_archive_and_restore_need_a_reason_and_an_archived_exhibit_refuses_edits():
    client = admin_client()
    parent = exhibit(client)
    for verb in ("archive", "restore"):
        assert (
            "reason"
            in refused(send(client, "POST", exhibit_url(parent["id"], f"/{verb}"), {"version": 1}))["errors"]
        )
    assert flip(client, parent, "archive", "Closed down").status_code == 200
    archived = client.get(exhibit_url(parent["id"])).json()["exhibit"]
    assert refused(patch(client, archived, title="Nope"))["errors"] == {
        "exhibit": "This exhibit is archived. Restore it first."
    }
    assert refused(flip(client, archived, "archive"))["errors"] == {
        "exhibit": "This exhibit is already archived."
    }
    assert flip(client, archived, "restore", "Reopened").status_code == 200
    restored = client.get(exhibit_url(parent["id"])).json()["exhibit"]
    assert restored["archived_at"] is None
    assert refused(flip(client, restored, "restore"))["errors"] == {
        "exhibit": "This exhibit is not archived."
    }
    rows = {row.metadata["operation"]: row.reason for row in exhibit_audits(parent["id"])}
    assert rows == {"create": "", "archive": "Closed down", "restore": "Reopened"}


def test_the_exhibit_list_filters_by_search_and_archive_state():
    client = admin_client()
    live = exhibit(client, title="Robotics Row")
    gone = exhibit(client, title="Old Row")
    flip(client, gone, "archive")
    names = lambda response: [e["title"] for e in response.json()["results"]]  # noqa: E731
    assert names(client.get(EXHIBITS)) == ["Robotics Row"]
    assert names(client.get(EXHIBITS, {"archived": "true"})) == ["Old Row"]
    assert len(client.get(EXHIBITS, {"archived": "all"}).json()["results"]) == 2
    assert names(client.get(EXHIBITS, {"q": "robot"})) == ["Robotics Row"]
    refused(client.get(EXHIBITS, {"archived": "maybe"}))
    assert live["id"] != gone["id"]


@pytest.mark.srs("FR-API-19", scope="infrastructure")
def test_an_exhibit_slug_change_needs_confirmation_once_a_child_event_was_published_and_reserves_no_alias():
    client = admin_client()
    parent = exhibit(client, slug="arena-old")
    assert patch(client, parent, slug="arena-draft").status_code == 200  # no child published: free
    parent = client.get(exhibit_url(parent["id"])).json()["exhibit"]
    advance(client, create_event(client, exhibit_id=parent["id"], **ready_fields()), "PUBLISHED")
    warning = refused(patch(client, parent, slug="arena-new"))
    assert warning["errors"] == {"slug": slugs.SLUG_WARNING}
    assert refused(patch(client, parent, slug="arena-new", confirm_slug_change=True))["errors"] == {
        "reason": slugs.CONFIRM_REASON_MESSAGE
    }
    done = patch(client, parent, slug="arena-new", confirm_slug_change=True, reason="Rebrand")
    assert done.status_code == 200
    row = exhibit_audits(parent["id"]).filter(metadata__slug_change_confirmed=True).get()
    assert row.reason == "Rebrand"
    assert exhibit(client, slug="arena-draft")["slug"] == "arena-draft"  # exhibits reserve no old slug
