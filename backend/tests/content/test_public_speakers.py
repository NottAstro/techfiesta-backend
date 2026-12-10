# ruff: noqa: S101  (test assertions)
"""`GET /api/speakers` (FR-CNT-21, FR-CNT-22; plan §6.2, CS-6, CS-10, CS-12; review Low: draft links, no
ids)."""

from __future__ import annotations

import pytest
from django.test import Client

from tests.content.content_helpers import SPEAKERS, admin_client, new_speaker, patch, send
from tests.events.helpers import advance, create_event, event_url, ready_fields

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

PUBLIC = "/api/speakers"
ROW_KEYS = {
    "kind",
    "name",
    "title",
    "organisation",
    "biography",
    "photo",
    "event",
    "session_title",
    "session_time",
}


def url(row: dict) -> str:
    return f"{SPEAKERS}/{row['id']}"


def publish(client, row: dict) -> dict:
    response = patch(client, url(row), row, is_active=True)
    assert response.status_code == 200, response.content
    return response.json()["speaker"]


def rows(query: str = "") -> list[dict]:
    response = Client().get(PUBLIC + (f"?{query}" if query else ""))
    assert response.status_code == 200, response.content
    return response.json()["results"]


def names(query: str = "") -> list[str]:
    return [row["name"] for row in rows(query)]


@pytest.mark.srs("FR-CNT-21", "FR-CNT-22")
def test_the_public_list_holds_only_active_speakers_in_display_order_with_no_internal_field():
    """CS-10: drafts are hidden; order is `display_order`, then name. Review Low: no internal id, no version,
    no timestamp, no display order.

    Mutation caught: serve an inactive row, drop an ORDER BY, or add an internal field."""
    client = admin_client()
    new_speaker(client, name="Draft Dora")  # never published
    c = publish(client, new_speaker(client, name="Charlie", display_order=1))
    publish(client, new_speaker(client, name="Zeta", display_order=2))
    publish(client, new_speaker(client, name="Alpha", display_order=2))
    response = Client().get(PUBLIC)
    body = response.json()
    assert body["ok"] is True and body["count"] == 3 and body["next"] is None and body["previous"] is None
    assert names() == ["Charlie", "Alpha", "Zeta"]
    assert all(set(row) == ROW_KEYS for row in body["results"])
    assert c["id"] not in [value for row in body["results"] for value in row.values()]
    assert patch(client, url(c), c, is_active=False).status_code == 200  # taken down again
    assert names() == ["Alpha", "Zeta"]


@pytest.mark.srs("FR-CNT-22")
def test_a_speaker_linked_to_a_draft_event_shows_no_event_session_title_or_time():
    """Review Low: the event link, `session_title` and `session_time` appear only while the linked event is
    publicly visible. Published, they appear; archived again, they go.

    Mutation caught: show the link for a DRAFT event (its slug and title would leak)."""
    client = admin_client()
    event = create_event(client, **ready_fields())
    publish(
        client,
        new_speaker(
            client,
            name="Linked",
            event_id=event["id"],
            session_title="Opening keynote",
            session_time="2027-02-18T10:30:00+05:30",
        ),
    )
    hidden = rows()[0]
    assert (hidden["event"], hidden["session_title"], hidden["session_time"]) == (None, None, None)
    assert event["slug"] not in Client().get(PUBLIC).content.decode()

    event = advance(client, event, "PUBLISHED")
    shown = rows()[0]
    assert shown["event"] == {"slug": event["slug"], "title": event["title"]}
    assert (shown["session_title"], shown["session_time"]) == ("Opening keynote", "2027-02-18T10:30:00+05:30")

    archived = send(
        client,
        "POST",
        event_url(event["id"], "/archive"),
        {"version": event["version"], "reason": "Withdrawn"},
    )
    assert archived.status_code == 200, archived.content
    again = rows()[0]
    assert (again["event"], again["session_title"], again["session_time"]) == (None, None, None)


def test_a_speaker_with_no_event_link_keeps_the_session_it_was_given():
    """Interpretation (4.2a report): the Low item hides session fields only for a link to a hidden event; with
    no link there is nothing to leak, and FR-CNT-21 allows an "event or session"."""
    client = admin_client()
    publish(
        client,
        new_speaker(
            client, name="Solo", session_title="Fireside chat", session_time="2027-02-19T15:00:00+05:30"
        ),
    )
    row = rows()[0]
    assert (row["event"], row["session_title"], row["session_time"]) == (
        None,
        "Fireside chat",
        "2027-02-19T15:00:00+05:30",
    )


@pytest.mark.srs("FR-CNT-22")
def test_the_event_filter_takes_a_current_or_retired_slug_and_a_hidden_or_unknown_one_gives_nothing():
    """CS-12: `?event=` by current slug and by alias (FR-API-19); a draft event and an unknown slug give the
    same empty list, so the two cannot be told apart.

    Mutation caught: no alias lookup, or an unfiltered list for a hidden event."""
    client = admin_client()
    event = advance(client, create_event(client, slug="open-quiz", **ready_fields()), "PUBLISHED")
    draft = create_event(client, slug="secret-draft", **ready_fields())
    publish(client, new_speaker(client, name="Linked", event_id=event["id"]))
    publish(client, new_speaker(client, name="OnDraft", event_id=draft["id"]))
    publish(client, new_speaker(client, name="Free"))
    assert names("event=open-quiz") == ["Linked"]
    renamed = send(
        client,
        "PATCH",
        event_url(event["id"]),
        {
            "version": event["version"],
            "slug": "open-quiz-2027",
            "confirm_slug_change": True,
            "reason": "Rebrand",
        },
    )
    assert renamed.status_code == 200, renamed.content
    assert names("event=open-quiz-2027") == ["Linked"] and names("event=open-quiz") == ["Linked"]  # the alias
    assert names("event=secret-draft") == [] == names("event=no-such-event")
    assert sorted(names()) == ["Free", "Linked", "OnDraft"]


def test_the_kind_filter_and_the_refusals_of_a_bad_filter():
    client = admin_client()
    publish(client, new_speaker(client, name="Sam", kind="SPEAKER"))
    publish(client, new_speaker(client, name="Judy", kind="JUDGE"))
    assert names("kind=JUDGE") == ["Judy"] and names("kind=SPEAKER") == ["Sam"]
    bad_kind = Client().get(PUBLIC + "?kind=GUEST")
    assert bad_kind.status_code == 400 and list(bad_kind.json()["errors"]) == ["kind"]
    bad_event = Client().get(PUBLIC + "?event=Not%20A%20Slug")
    assert bad_event.status_code == 400 and list(bad_event.json()["errors"]) == ["event"]
    assert Client().get(PUBLIC + "?event=" + "a" * 81).status_code == 400


def test_a_biography_is_stored_and_served_as_markdown_source_never_as_html():
    """OQ-1 (SD-112): the API carries the source; Team A renders it with raw HTML disabled. Mutation caught:
    any conversion to HTML on the way out."""
    client = admin_client()
    source = "Works on **robotics**.\n\n- one\n- two\n\nSee [the page](https://example.org/a)."
    publish(client, new_speaker(client, name="Md", biography=source))
    assert rows()[0]["biography"] == source


def test_the_list_is_paginated_with_the_standard_envelope_and_a_page_size_of_500():
    client = admin_client()
    for n in range(3):
        publish(client, new_speaker(client, name=f"S{n}"))
    body = Client().get(PUBLIC + "?page_size=2").json()
    assert body["count"] == 3 and len(body["results"]) == 2 and body["next"] and body["previous"] is None
    assert (
        len(Client().get(PUBLIC + "?page_size=100000").json()["results"]) == 3
    )  # capped at 500, not refused
    assert Client().get(PUBLIC + "?page=9").status_code == 404
