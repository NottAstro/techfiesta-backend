# ruff: noqa: S101  (test assertions)
"""Caching of every public-content route (FR-API-10; plan §12, CS-7, CS-4, M-2, M-6).

Parametrised over `PUBLIC_CONTENT_VIEWS`, so a route 4.2b or 4.7b adds to the set joins every test here (it
also needs a world entry and a mutation below, or `test_every_public_view_has_a_world_entry` fails)."""

from __future__ import annotations

import ast
import inspect
import re
import textwrap

import pytest
from django.conf import settings
from django.test import Client
from django.urls import resolve

from apps.accounts.middleware import PUBLIC_CONTENT_VIEWS
from apps.accounts.models import Role
from apps.events.models import RegisterableEvent, ScheduleSlot
from tests.content import test_content_images_fixtures as fx
from tests.content.content_helpers import (
    FAQ,
    SPEAKERS,
    SPONSORS,
    admin_client,
    client_for,
    idle,
    make_account,
    new_faq,
    new_speaker,
    new_sponsor,
    patch,
    upload,
)
from tests.events.public_helpers import add_slot, festival, make_event
from tests.festival.fest_helpers import configured

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

STRONG = re.compile(r'"[0-9a-f]{32}"')
ALL_ROUTES = sorted(PUBLIC_CONTENT_VIEWS)


class World:
    """One of everything, published, and a way to change each public route's body."""

    def __init__(self) -> None:
        self.admin = admin_client()
        sponsor = new_sponsor(self.admin)
        self.sponsor = upload(self.admin, f"{SPONSORS}/{sponsor['id']}/logo", sponsor).json()["sponsor"]
        self.sponsor = patch(self.admin, f"{SPONSORS}/{sponsor['id']}", self.sponsor, is_active=True).json()[
            "sponsor"
        ]
        speaker = new_speaker(self.admin)
        self.speaker = patch(self.admin, f"{SPEAKERS}/{speaker['id']}", speaker, is_active=True).json()[
            "speaker"
        ]
        faq = new_faq(self.admin)
        self.faq = patch(self.admin, f"{FAQ}/{faq['id']}", faq, is_published=True).json()["entry"]
        # 4.2b (plan §10.1, EF-13): a published event with a slot, by the ORM, for the three event routes.
        festival(days=1)
        self.event = make_event("World Event", "world-event")
        self.slot = add_slot(self.event, 1, "10:00", "11:00", "World Hall", None)
        # 4.7b1 (plan 13.4): a live announcement for the new public route.
        from tests.content.announcement_helpers import make_announcement

        self.announcement = make_announcement(title="World notice")
        self.counter = 0

    @property
    def image_path(self) -> str:
        return f"/api/content/images/{self.sponsor['logo']['name']}"

    def path(self, name: str) -> str:
        return {
            "public-fest": "/api/fest",
            "public-sponsors": "/api/sponsors",
            "public-speakers": "/api/speakers",
            "public-faq": "/api/faq",
            "public-content-image": self.image_path,
            "public-events": "/api/events",  # 4.2b (plan §10.1)
            "public-event": "/api/events/world-event",
            "public-schedule": "/api/schedule",
            "public-announcements": "/api/announcements",  # 4.7b1
        }[name]

    def change(self, name: str) -> str:
        """Change what `name` serves; returns the path to read afterwards (a new image has a new name)."""
        self.counter += 1
        n = self.counter
        if name == "public-fest":
            configured(self.admin, {"city": f"City {n}"})
        elif name == "public-sponsors":
            self.sponsor = patch(
                self.admin, f"{SPONSORS}/{self.sponsor['id']}", self.sponsor, name=f"Renamed {n}"
            ).json()["sponsor"]
        elif name == "public-speakers":
            self.speaker = patch(
                self.admin, f"{SPEAKERS}/{self.speaker['id']}", self.speaker, name=f"Renamed {n}"
            ).json()["speaker"]
        elif name == "public-faq":
            self.faq = patch(self.admin, f"{FAQ}/{self.faq['id']}", self.faq, answer=f"Changed {n}.").json()[
                "entry"
            ]
        elif name == "public-content-image":
            self.sponsor = upload(
                self.admin, f"{SPONSORS}/{self.sponsor['id']}/logo", self.sponsor, fx.jpeg_baseline()
            ).json()["sponsor"]
        elif name in (
            "public-events",
            "public-event",
        ):  # 4.2b: a title change reaches the list and the detail
            RegisterableEvent.objects.filter(pk=self.event.pk).update(title=f"Renamed event {n}")
        elif name == "public-schedule":  # 4.2b: a venue change reaches the schedule
            ScheduleSlot.objects.filter(pk=self.slot.pk).update(venue=f"Hall {n}")
        elif (
            name == "public-announcements"
        ):  # 4.7b1: an edit reaches the list (each update raises the version)
            from django.db.models import F

            type(self.announcement).objects.filter(pk=self.announcement.pk).update(
                title=f"Renamed notice {n}", version=F("version") + 1
            )
        else:
            raise AssertionError(f"no mutation for {name}")
        return self.path(name)


@pytest.fixture
def world() -> World:
    return World()


def test_every_public_view_has_a_world_entry(world):
    """A route added to `PUBLIC_CONTENT_VIEWS` must join these tests: it needs a path and a mutation here."""
    for name in PUBLIC_CONTENT_VIEWS:
        assert world.path(name)
    # 4.2b (plan §10.1, EF-13): the set pinned eight names; 4.7b1 adds public-announcements (nine).
    assert PUBLIC_CONTENT_VIEWS == {
        "public-fest",
        "public-sponsors",
        "public-speakers",
        "public-faq",
        "public-content-image",
        "public-events",
        "public-event",
        "public-schedule",
        "public-announcements",
    }


@pytest.mark.srs("FR-API-10")
@pytest.mark.parametrize("name", ALL_ROUTES)
def test_a_strong_etag_and_a_304_on_a_match_on_a_star_and_on_a_weak_validator(name, world):
    """CS-7, 4.1 S-7. Mutation caught: a weak or missing ETag, no 304, or a `*` / `W/` that is not
    honoured."""
    path = world.path(name)
    first = Client().get(path)
    assert first.status_code == 200 and STRONG.fullmatch(first["ETag"]), first["ETag"]
    etag = first["ETag"]
    for header in (etag, "*", f"W/{etag}", f'"other", {etag}'):
        again = Client().get(path, HTTP_IF_NONE_MATCH=header)
        assert again.status_code == 304 and again.content == b"" and again["ETag"] == etag, header
        assert again["Cache-Control"] == first["Cache-Control"]
    assert Client().get(path, HTTP_IF_NONE_MATCH='"0123456789abcdef0123456789abcdef"').status_code == 200
    assert Client().get(path)["ETag"] == etag  # stable while nothing changes


@pytest.mark.srs("FR-API-10")
@pytest.mark.parametrize("name", ALL_ROUTES)
def test_head_carries_the_same_validator_and_no_body(name, world):
    path = world.path(name)
    get, head = Client().get(path), Client().head(path)
    assert head.status_code == 200 and head["ETag"] == get["ETag"] and head.content == b""
    assert head["Cache-Control"] == get["Cache-Control"]


@pytest.mark.srs("FR-API-10")
@pytest.mark.parametrize("name", ALL_ROUTES)
def test_a_change_gives_a_new_etag_at_once(name, world):
    """NFR-API-1 "invalidation" by construction: no payload cache. Mutation caught: a cached body or an ETag
    that ignores the content."""
    before = Client().get(world.path(name))["ETag"]
    after_path = world.change(name)
    after = Client().get(after_path)
    assert after.status_code == 200 and after["ETag"] != before
    assert (
        Client().get(after_path, HTTP_IF_NONE_MATCH=before).status_code == 200
    )  # the old tag no longer matches


@pytest.mark.srs("FR-API-10")
@pytest.mark.parametrize("name", ALL_ROUTES)
def test_an_anonymous_response_has_the_cache_policy_no_cookie_and_varies_on_cookie(name, world):
    """CS-7: JSON is `no-cache` (always revalidated); an image is `public, max-age=3600` (CS-4). Anonymous
    callers get no cookie. The review M-2 correction: every response varies on `Cookie`.

    Mutation caught: the wrong policy for either kind, or a cookie set on an anonymous read."""
    response = Client().get(world.path(name))
    expected = "public, max-age=3600" if name == "public-content-image" else "no-cache"
    assert response["Cache-Control"] == expected
    assert not response.cookies and "Set-Cookie" not in response
    assert "Cookie" in response["Vary"]


@pytest.mark.srs("FR-API-10")
@pytest.mark.parametrize("name", ALL_ROUTES)
def test_a_signed_in_caller_gets_a_private_response(name, world):
    """CS-7: a shared cache must not store a response made for a signed-in caller."""
    client = client_for(make_account(Role.VOLUNTEER))
    response = client.get(world.path(name))
    assert response.status_code == 200
    expected = "private, max-age=3600" if name == "public-content-image" else "private, no-cache"
    assert response["Cache-Control"] == expected and "public" not in response["Cache-Control"]
    assert STRONG.fullmatch(response["ETag"]) and "Cookie" in response["Vary"]


@pytest.mark.srs("FR-API-10")
@pytest.mark.parametrize("name", ALL_ROUTES)
def test_an_idle_session_flush_never_rides_on_a_public_response(name, world):
    """M-2, H L2: the middleware ends an idle session and the response deletes the cookie. Such a response is
    exactly `private, no-store`: the helper no longer sees a live session, so only the cookie middleware makes
    it safe.

    Mutation caught: remove `PrivateCookieResponseMiddleware` (the response would carry `no-cache`, or for an
    image `public, max-age=3600`, together with a `Set-Cookie`)."""
    client = client_for(make_account(Role.VOLUNTEER))
    idle(45)
    response = client.get(world.path(name))
    assert response.status_code == 200
    assert settings.SESSION_COOKIE_NAME in response.cookies  # the cookie is deleted by the flush
    assert response["Cache-Control"] == "private, no-store"


@pytest.mark.srs("FR-API-10")
@pytest.mark.parametrize("name", ALL_ROUTES)
def test_a_malformed_csrf_cookie_is_reminted_and_the_response_is_private_no_store(name, world):
    """M-2: Django mints a new CSRF token for a malformed `csrftoken` cookie, after the view returned. A
    response with `Set-Cookie` must not be publicly cacheable, so the cookie middleware makes it `private,
    no-store`.

    Mutation caught: remove `PrivateCookieResponseMiddleware` (the image would carry `public, max-age=3600`
    together with a `Set-Cookie`, which a shared cache could hand to another visitor)."""
    client = Client()
    client.cookies[settings.CSRF_COOKIE_NAME] = "not-a-valid-token"
    response = client.get(world.path(name))
    assert response.status_code == 200
    assert settings.CSRF_COOKIE_NAME in response.cookies
    assert response["Cache-Control"] == "private, no-store"


# --- M-6: every public route answers through the shared entry points --------------------------------------


def _calls(function) -> set[str]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    return {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}


@pytest.mark.srs("FR-API-10", scope="infrastructure")
def test_every_public_view_answers_through_public_json_or_public_bytes():
    """M-6. The registry check: a public route that built its own response would skip the ETag, the 304, the
    cache policy and the per-address limit. Mutation caught: a public view whose `get` calls neither
    helper."""
    from tests.security.routes import walk

    seen = set()
    for route in walk("config.urls"):
        name = resolve(route.url, urlconf="config.urls").view_name
        if name not in PUBLIC_CONTENT_VIEWS:
            continue
        seen.add(name)
        assert route.drf_view is not None
        used = _calls(route.drf_view.get)
        assert used & {"public_json", "public_bytes"}, f"{name} bypasses the public-content helpers"
    assert seen == set(PUBLIC_CONTENT_VIEWS)


@pytest.mark.srs("FR-API-10", scope="infrastructure")
def test_the_registry_check_would_fail_for_a_bypassing_view():
    """The check above is not vacuous: a view that builds its own `Response` is caught by the same
    inspection."""

    class Bypassing:
        def get(self, request):
            return Response({})  # noqa: F821  (never executed: only parsed)

    assert not _calls(Bypassing.get) & {"public_json", "public_bytes"}
