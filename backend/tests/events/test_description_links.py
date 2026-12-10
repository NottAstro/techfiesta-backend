# ruff: noqa: S101  (test assertions)
"""The link rule on event and exhibit descriptions (slice 4.2b plan §6, EF-15; SD-113; review M-1, L-6, L-8).

The descriptions are Markdown under SD-108 (2) and reach the public site, so they follow the rule that 4.2a's
CS-14 set for the FAQ and biographies: `https` or `mailto` links only, no images, no bare `http://` or
`www.`. The scan moved to `apps.events.markdown`; `apps.content.validation` re-exports it unchanged."""

from __future__ import annotations

import time

import pytest

from apps.content import validation as cv
from apps.events import markdown as em
from apps.events.models import ParentExhibit, RegisterableEvent
from tests.events.helpers import (
    EVENTS,
    EXHIBITS,
    admin_client,
    create_event,
    event_url,
    exhibit,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

REFUSED = [
    ("javascript", "[a](javascript:alert(1))"),
    ("data", "[a](data:text/html;base64,PHNjcmlwdD4=)"),
    ("http", "[a](http://example.org)"),
    ("www", "see www.example.org"),
    ("image", "![x](https://example.org/a.png)"),
    ("angle autolink", "<javascript:x>"),
    ("reference definition", "[a]: http://x.example"),
]
ACCEPTED = [
    ("https", "Read [the rules](https://example.org/rules) first."),
    ("mailto", "Write to [us](mailto:team@example.org)."),
    ("plain", "No links here, only **bold** text."),
]


@pytest.fixture
def admin():
    return admin_client()


@pytest.mark.srs("FR-CNT-25", scope="infrastructure")
def test_the_content_names_are_the_events_objects_the_constants_included():
    """M-1: the move is an identity. Every moved name is the same object under `content.validation`, so 4.2a's
    tests and behaviour are unchanged.

    Mutation caught: a copy of the scan left in `content.validation` (two rules that can drift), or a moved
    name no longer re-exported (the 4.2a tests would fail to import it)."""
    for name in (
        "link_problem",
        "checked_markdown",
        "destination_problem",
        "LINK_MESSAGE",
        "REFERENCE_MESSAGE",
        "IMAGE_MESSAGE",
        "LINK_SPACE_MESSAGE",
        "BARE_MESSAGE",
        "MALFORMED_MESSAGE",
    ):
        assert getattr(cv, name) is getattr(em, name), name


@pytest.mark.srs("FR-API-4", "FR-API-13", scope="infrastructure")
@pytest.mark.parametrize(("label", "text"), REFUSED, ids=[r[0] for r in REFUSED])
def test_an_event_or_exhibit_description_with_a_refused_link_is_a_400_on_the_field(label, text, admin):
    """EF-15: on create and on update, for both resources, the refusal names `errors.description`, and
    nothing is stored.

    Mutation caught: the rule left out of either parser, on create or on update."""
    events, exhibits = RegisterableEvent.objects.count(), ParentExhibit.objects.count()
    body = refused(send(admin, "POST", EVENTS, {"title": "T", "slug": "t-event", "description": text}))
    assert "description" in body["errors"], label
    body = refused(send(admin, "POST", EXHIBITS, {"title": "T", "slug": "t-exhibit", "description": text}))
    assert "description" in body["errors"], label
    assert (RegisterableEvent.objects.count(), ParentExhibit.objects.count()) == (events, exhibits)

    event, shown = create_event(admin), exhibit(admin)
    patched = send(admin, "PATCH", event_url(event["id"]), {"version": event["version"], "description": text})
    assert "description" in refused(patched)["errors"], label
    patched = send(
        admin, "PATCH", f"{EXHIBITS}/{shown['id']}", {"version": shown["version"], "description": text}
    )
    assert "description" in refused(patched)["errors"], label
    assert RegisterableEvent.objects.get(pk=event["id"]).description == ""
    assert ParentExhibit.objects.get(pk=shown["id"]).description == ""


@pytest.mark.srs("FR-API-4", "FR-API-13", scope="infrastructure")
@pytest.mark.parametrize(("label", "text"), ACCEPTED, ids=[r[0] for r in ACCEPTED])
def test_https_and_mailto_links_and_plain_text_are_accepted_and_stored_as_sent(label, text, admin):
    """Mutation caught: a rule so strict that ordinary descriptions are refused."""
    created = send(admin, "POST", EVENTS, {"title": "T", "slug": "t-event", "description": text})
    assert created.status_code == 201, created.content
    assert created.json()["event"]["description"] == text
    made = send(admin, "POST", EXHIBITS, {"title": "T", "slug": "t-exhibit", "description": text})
    assert made.status_code == 201, made.content
    assert made.json()["exhibit"]["description"] == text


@pytest.mark.srs("FR-API-4", "FR-API-13", scope="infrastructure")
def test_a_stored_http_description_survives_a_patch_that_leaves_it_out_but_not_one_that_sends_it(admin):
    """L-8: the rule applies whenever a description is SENT, changed or not. A description saved before 4.2b
    is never re-checked while the request leaves it out (the portal sends it only when it changed).

    Mutation caught: the stored text re-checked on every update (the title PATCH would be refused), or the
    rule applied only when the text changes (re-sending the same bad text would pass)."""
    event, shown = create_event(admin), exhibit(admin)
    old = "Older text, see http://example.org for more."
    RegisterableEvent.objects.filter(pk=event["id"]).update(description=old)
    ParentExhibit.objects.filter(pk=shown["id"]).update(description=old)
    renamed = send(
        admin, "PATCH", event_url(event["id"]), {"version": event["version"], "title": "New title"}
    )
    assert renamed.status_code == 200, renamed.content
    renamed = send(admin, "PATCH", f"{EXHIBITS}/{shown['id']}", {"version": shown["version"], "title": "New"})
    assert renamed.status_code == 200, renamed.content
    assert RegisterableEvent.objects.get(pk=event["id"]).description == old
    assert ParentExhibit.objects.get(pk=shown["id"]).description == old

    current = send(admin, "GET", event_url(event["id"])).json()["event"]
    resent = send(admin, "PATCH", event_url(event["id"]), {"version": current["version"], "description": old})
    assert "description" in refused(resent)["errors"]
    current = send(admin, "GET", f"{EXHIBITS}/{shown['id']}").json()["exhibit"]
    resent = send(
        admin, "PATCH", f"{EXHIBITS}/{shown['id']}", {"version": current["version"], "description": old}
    )
    assert "description" in refused(resent)["errors"]


@pytest.mark.srs("FR-API-4", scope="infrastructure")
def test_a_text_with_more_than_200_link_candidates_is_refused_quickly_with_the_split_message():
    """L-6: the scan was quadratic on `"](" * 5000`. It now counts the candidates first and refuses a text
    with more than 200, so the work is bounded. 200 candidates are still accepted.

    Mutation caught: the cap removed (the 5000-candidate text is scanned in full, or accepted), or an
    off-by-one at 200 or 201."""
    started = time.perf_counter()
    assert em.link_problem("](" * 5000) == "Too many links to check; split the text."
    assert em.link_problem("]:" * 5000) == em.TOO_MANY_LINKS_MESSAGE
    assert time.perf_counter() - started < 2.0
    link = "[a](https://example.org) "
    assert em.link_problem(link * 200) is None
    assert em.link_problem(link * 201) == em.TOO_MANY_LINKS_MESSAGE


@pytest.mark.srs("FR-API-4", scope="infrastructure")
def test_the_candidate_cap_reaches_the_description_field_as_a_400(admin):
    """Mutation caught: the cap enforced in the scan but lost on the way to the field error."""
    body = refused(send(admin, "POST", EVENTS, {"title": "T", "slug": "t-event", "description": "](" * 5000}))
    assert body["errors"]["description"] == "Too many links to check; split the text."
