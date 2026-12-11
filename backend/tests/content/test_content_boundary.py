# ruff: noqa: S101  (test assertions)
"""The content boundary (FR-CNT-1, FR-CNT-2, FR-CNT-3; plan §12, CS-8, CS-22).

FR-CNT-1/2: every content route built so far answers anonymously and is read-only. They stay held at Partial
in `scripts/srs_trace.py` (announcements are 4.7b's; 4.2b added the event feed and schedule to this boundary,
plan §10.1, EF-16). FR-CNT-3: nothing exists for About text or club blurbs."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings
from django.test import Client
from django.urls import resolve

from apps.accounts.middleware import PUBLIC_CONTENT_VIEWS
from apps.content.models import Announcement, FaqEntry, Speaker, Sponsor
from apps.events.models import RegisterableEvent
from tests.content.content_helpers import admin_client, new_faq, new_speaker, new_sponsor
from tests.content.test_public_content_caching import World
from tests.security.routes import UNSAFE_METHODS, walk

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-CNT-1", "FR-CNT-2")
def test_each_built_content_route_answers_anonymously_with_the_system_of_record():
    """FR-CNT-1: the system is the source of truth for content that changes, exposed through public APIs. Each
    public route (five in 4.2a, eight since 4.2b) answers a caller with no account, from the stored rows.

    Mutation caught: a content route that needs a sign-in, or one that answers from something other than the
    stored rows."""
    world = World()
    assert Client().get("/api/fest").json()["fest"]["name"] is None  # nothing configured: the stored null
    assert Client().get("/api/sponsors").json()["tiers"][0]["sponsors"][0]["name"] == world.sponsor["name"]
    assert Client().get("/api/speakers").json()["results"][0]["name"] == world.speaker["name"]
    assert Client().get("/api/faq").json()["results"][0]["question"] == world.faq["question"]
    assert Client().get(world.image_path)["Content-Type"] == "image/png"
    # 4.2b (plan §10.1, FR-CNT-1/2): the event feed and schedule answer anonymously from the stored rows too.
    assert Client().get("/api/events").json()["results"][0]["title"] == world.event.title
    assert Client().get("/api/events/world-event").json()["event"]["id"] == world.event.ref
    assert Client().get("/api/schedule").json()["days"][0]["slots"][0]["event"]["slug"] == "world-event"


@pytest.mark.srs("FR-CNT-1", "FR-CNT-2")
@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_the_public_content_routes_are_read_only(method):
    """FR-CNT-1 "read-only public APIs": an unsafe method on any public route is a 405 and changes nothing,
    even for an Admin holding a valid CSRF token.

    Mutation caught: a public view that gains a write handler."""
    world = World()
    # 4.2b (plan §10.1): the event's `version` joins what must not change through a public route.
    stored = (
        Sponsor.objects.get().version,
        Speaker.objects.get().version,
        FaqEntry.objects.get().version,
        RegisterableEvent.objects.get().version,
        Announcement.objects.get().version,  # 4.7b1: announcements join the boundary
    )
    admin = world.admin
    token = admin.cookies[settings.CSRF_COOKIE_NAME].value
    for route in walk("config.urls"):
        name = resolve(route.url, urlconf="config.urls").view_name
        if name not in PUBLIC_CONTENT_VIEWS:
            continue
        assert not route.accepts(method), f"{name} handles {method}"
        for client in (Client(), admin):
            response = client.generic(
                method, world.path(name), "{}", "application/json", HTTP_X_CSRFTOKEN=token
            )
            assert response.status_code in (403, 405), (
                name,
                method,
                response.status_code,
            )  # 403: CSRF for anon
            assert response.status_code != 200
    after = (
        Sponsor.objects.get().version,
        Speaker.objects.get().version,
        FaqEntry.objects.get().version,
        RegisterableEvent.objects.get().version,
        Announcement.objects.get().version,
    )
    assert after == stored  # nothing was written through any public route


@pytest.mark.srs("FR-CNT-3")
def test_there_is_no_model_route_or_portal_page_for_about_text_or_club_blurbs():
    """FR-CNT-3: static editorial text must not need an Admin CRUD screen. The content model set is exact; no
    route path names `about` or `club`; and the portal has no such page.

    Mutation caught: a new model or route for editorial text."""
    models = {model.__name__ for model in apps.get_app_config("content").get_models()}
    # Deliberate change (4.7b1 plan 12): the announcement and its dispatch are content too (editorial text is
    # still not a model).
    assert models == {
        "SponsorTier",
        "Sponsor",
        "Speaker",
        "FaqEntry",
        "ContentImage",
        "Announcement",
        "AnnouncementDispatch",
    }
    for route in walk("config.urls"):
        assert "about" not in route.url.lower() and "club" not in route.url.lower(), route.url
    pages = Path(settings.BASE_DIR).parent / "admin-portal" / "src" / "pages"
    if pages.is_dir():  # the portal is built by another team member; skip when it is not checked out
        for path in pages.rglob("*"):
            assert "about" not in path.name.lower() and "club" not in path.name.lower(), path


def test_content_records_stay_out_of_the_public_payloads_until_they_are_public():
    """A control for the boundary: drafts of all three kinds exist, and no public route shows any of them."""
    client = admin_client()
    new_sponsor(client, name="Draft sponsor")
    new_speaker(client, name="Draft speaker")
    new_faq(client, question="Draft question?")
    for path in ("/api/sponsors", "/api/speakers", "/api/faq"):
        text = Client().get(path).content.decode()
        assert "Draft" not in text, path
