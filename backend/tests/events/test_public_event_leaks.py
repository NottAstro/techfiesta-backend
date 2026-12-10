# ruff: noqa: S101  (test assertions)
"""No public response reveals a hidden event (slice 4.2b plan §5, EF-2, EF-12; 4.2a CS-12; review L-1).

The world: a visible event V in exhibit X, and these hidden records, every text field of each carrying a
unique marker:
* D: a DRAFT event in exhibit X, with a slot on day 1; V requires it.
* D2: a second DRAFT event, alone in exhibit Y.
* A: published (slug retired to the alias `zqx-old`), made a prerequisite of V BEFORE it was archived (an
  archived prerequisite is kept), then archived, in the archived exhibit Z.
* A speaker linked to D (the baseline has the speaker with no link and no session fields).
Every read must leave the bytes and the ETags of the public routes exactly as they were without the hidden
records."""

from __future__ import annotations

from urllib.parse import urlparse

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import Role
from apps.content.models import Speaker
from apps.events.models import EventStaffAssignment, RegisterableEvent, StaffKind
from tests.events.public_helpers import (
    EVENTS,
    SCHEDULE,
    add_slot,
    alias,
    archive,
    creator,
    eligible_campuses,
    festival,
    get,
    make_campus,
    make_category,
    make_event,
    make_exhibit,
    raise_read_limit,
    require,
)
from tests.festival.fest_helpers import client_for, make_account

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

PUBLIC_PATHS = [
    "/api/fest",
    "/api/sponsors",
    "/api/speakers",
    "/api/faq",
    EVENTS,
    "/api/events/leakv",
    SCHEDULE,
]
MARKERS = ["leakd", "leakd2", "leaka", "leakz", "leaky", "zqx-old"]


@pytest.fixture(autouse=True)
def _reads():
    raise_read_limit()


class World:
    """The visible baseline first; `hide()` then adds every hidden record."""

    def __init__(self) -> None:
        festival(days=2)
        self.exhibit_x = make_exhibit("Gallery X", "gallery-x", description="The visible gallery")
        self.v = make_event(
            "Visible Event", "leakv", category=make_category("Open Cat"), parent_exhibit=self.exhibit_x
        )
        add_slot(self.v, 1, "10:00", "11:00", "Visible Hall", "Visible note")
        self.speaker = Speaker.objects.create(kind="SPEAKER", name="Plain Speaker", is_active=True)
        # Campuses are public festival data (`GET /api/fest`), so the one the hidden event is restricted to
        # exists in the baseline under a neutral name; only the restriction must stay hidden.
        self.campus = make_campus("Restricted Campus")

    def etags(self, paths=PUBLIC_PATHS) -> dict[str, str]:
        return {path: get(path)["ETag"] for path in paths}

    def hide(self) -> None:
        owner = creator()
        self.d = make_event(
            "LeakD Draft Title",
            "leakd-draft",
            state="DRAFT",
            category=make_category("LeakD Category"),
            parent_exhibit=self.exhibit_x,
            organising_club="LeakD Club",
            description="LeakD description",
        )
        add_slot(self.d, 1, "09:00", "10:00", "LeakD Venue", "LeakD note")
        eligible_campuses(self.d, self.campus)
        exhibit_y = make_exhibit("LeakY Exhibit", "leaky-exhibit", description="LeakY description")
        self.d2 = make_event(
            "LeakD2 Second Draft",
            "leakd2-draft",
            state="DRAFT",
            parent_exhibit=exhibit_y,
            organising_club="LeakD2 Club",
            description="LeakD2 description",
        )
        add_slot(self.d2, 1, "08:00", "08:30", "LeakD2 Venue", "LeakD2 note")
        exhibit_z = make_exhibit("LeakZ Exhibit", "leakz-exhibit", description="LeakZ description")
        self.a = make_event(
            "LeakA Archived Title",
            "leaka-current",
            category=make_category("LeakA Category"),
            parent_exhibit=exhibit_z,
            organising_club="LeakA Club",
            description="LeakA description",
        )
        add_slot(self.a, 1, "12:00", "13:00", "LeakA Venue", "LeakA note")
        alias(self.a, "zqx-old")
        require(self.v, self.d, self.a)  # A is a prerequisite of V before it is archived
        archive(self.a)
        archive(exhibit_z)
        Speaker.objects.filter(pk=self.speaker.pk).update(event=self.d)
        self.staff = make_account(Role.EVENT_COORDINATOR)
        EventStaffAssignment.objects.create(
            event=self.d, account=self.staff, kind=StaffKind.EVENT_COORDINATOR, assigned_by=owner
        )


@pytest.fixture
def world() -> World:
    return World()


def _every_page() -> list[dict]:
    """The pages of the list at one event a page, following `next`."""
    pages, url = [], f"{EVENTS}?page_size=1"
    while url:
        parsed = urlparse(url)
        response = Client().get(parsed.path, dict(pair.split("=") for pair in parsed.query.split("&")))
        assert response.status_code == 200
        pages.append(response.json())
        url = pages[-1]["next"]
    return pages


@pytest.mark.srs("FR-API-13", scope="infrastructure")
def test_no_marker_and_no_reference_of_a_hidden_event_appears_in_any_public_body(world):
    """EF-2, CS-12: not a title, slug, club, description, venue, note, category, campus, exhibit or reference
    of a DRAFT or archived event (nor the retired slug) in the bytes of any public response.

    Mutation caught: `publicly_visible` dropped from the list, the schedule, the exhibit list or the
    prerequisite read (each leaks one marker or reference below), or a hidden speaker link shown."""
    world.hide()
    texts = [get(path).content.decode().lower() for path in PUBLIC_PATHS]
    texts += [str(page).lower() for page in _every_page()]
    needles = [*MARKERS, world.d.ref.lower(), world.d2.ref.lower(), world.a.ref.lower()]
    for text in texts:
        for needle in needles:
            assert needle not in text, needle
    # The visible event is still there, so the search above is not vacuous.
    assert "visible event" in texts[4] and world.v.ref.lower() in texts[4]


@pytest.mark.srs("FR-API-13", scope="infrastructure")
def test_a_hidden_unknown_or_aliased_slug_gives_the_same_404_bytes(world):
    """EF-9, K-6: a DRAFT event, an archived event, the retired slug of an archived event and an unknown slug
    cannot be told apart (status, body and headers that matter).

    Mutation caught: a different message, status, header or alias answer for a hidden event."""
    world.hide()
    unknown = get(f"{EVENTS}/no-such-event")
    assert unknown.status_code == 404 and unknown.json()["code"] == "NOT_FOUND"
    assert unknown["Cache-Control"] == "no-store"
    for slug in (world.d.slug, world.d2.slug, world.a.slug, "zqx-old"):
        response = get(f"{EVENTS}/{slug}")
        assert response.status_code == 404, slug
        assert response.content == unknown.content, slug
        assert response["Cache-Control"] == "no-store" and "ETag" not in response, slug


@pytest.mark.srs("FR-API-13", scope="infrastructure")
def test_hidden_events_are_absent_from_the_count_the_exhibits_the_days_and_the_prerequisites(world):
    """Mutation caught: the hidden events counted, Y listed, D's slot on day 1, or D and A named in V's
    `prior_events` (the prerequisite rows exist, so each read would show them)."""
    world.hide()
    listed = get(EVENTS).json()
    assert listed["count"] == 1 and [r["slug"] for r in listed["results"]] == ["leakv"]
    assert [e["slug"] for e in listed["exhibits"]] == ["gallery-x"]  # not Y (only D2), not the archived Z
    assert listed["results"][0]["eligibility"]["prior_events"] == []
    day_one = get(SCHEDULE).json()["days"][0]["slots"]
    assert [(s["event"]["slug"], s["venue"]) for s in day_one] == [("leakv", "Visible Hall")]
    detail = get(f"{EVENTS}/leakv").json()["event"]
    assert detail["eligibility"]["prior_events"] == []


@pytest.mark.srs("FR-API-13", scope="infrastructure")
def test_the_etags_of_every_public_route_are_unchanged_by_the_hidden_records(world):
    """The baseline has the speaker with no link and no session fields; the hidden records, V's links to two
    of them and the speaker's link to D then arrive. Nothing public may change by one byte.

    Mutation caught: the same drops as the bytes test: any of them changes one of these ETags."""
    before = world.etags()
    world.hide()
    assert world.etags() == before


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
def test_an_admin_and_a_coordinator_assigned_to_a_draft_get_the_anonymous_answer(world):
    """EF-2 "no role widening": the body of each route and the ETag are the anonymous ones, and the draft
    stays 404 even for the Coordinator assigned to it.

    Mutation caught: a role-dependent branch (a staff caller shown drafts, or their own events)."""
    world.hide()
    anonymous = {path: get(path) for path in PUBLIC_PATHS}
    for account in (make_account(Role.ADMIN), world.staff):
        client = client_for(account)
        for path, expected in anonymous.items():
            response = client.get(path)
            assert response.status_code == 200 and response.content == expected.content, path
            assert response["ETag"] == expected["ETag"], path
        draft = client.get(f"{EVENTS}/{world.d.slug}")
        assert draft.status_code == 404 and draft.content == get(f"{EVENTS}/no-such-event").content


@pytest.mark.srs("FR-API-13", scope="infrastructure")
def test_restoring_an_archived_event_makes_it_visible_again_under_its_slug_and_its_alias(world):
    """The restore round trip: A is visible under the current slug and the retired one, in the list, the
    schedule and V's prerequisites; archiving it again hides it. A restored under an archived exhibit shows no
    exhibit (the defensive rule, 4.2b nit).

    Mutation caught: visibility cached or decided at archive time, an alias that stays hidden, or an archived
    exhibit named in the payload."""
    world.hide()
    RegisterableEvent.objects.filter(pk=world.a.pk).update(archived_at=None, archived_by=None)
    for slug in ("leaka-current", "zqx-old"):
        response = get(f"{EVENTS}/{slug}")
        assert response.status_code == 200, slug
        shown = response.json()["event"]
        assert shown["slug"] == "leaka-current" and shown["id"] == world.a.ref
        assert shown["parent_exhibit"] is None  # its exhibit Z is archived
    assert get(EVENTS).json()["count"] == 2
    assert "leakz" not in str(get(EVENTS).json()["exhibits"]).lower()
    prior = get(f"{EVENTS}/leakv").json()["event"]["eligibility"]["prior_events"]
    assert [p["slug"] for p in prior] == ["leaka-current"]  # D is still a hidden prerequisite
    assert {s["event"]["slug"] for s in get(SCHEDULE).json()["days"][0]["slots"]} == {
        "leakv",
        "leaka-current",
    }

    RegisterableEvent.objects.filter(pk=world.a.pk).update(archived_at=timezone.now(), archived_by=creator())
    assert get(f"{EVENTS}/zqx-old").status_code == 404 and get(EVENTS).json()["count"] == 1


@pytest.mark.srs("FR-CNT-21", scope="infrastructure")
def test_the_speaker_link_and_the_event_feed_use_the_same_visibility_predicate(world):
    """EF-12: an event is in the feed if and only if a speaker linked to it shows the link, in every state,
    and a speaker change never changes an event's ETag.

    Mutation caught: the feed and the speakers' link using different predicates (a state or archival flag
    that one shows and the other hides)."""
    states = ["DRAFT", "PUBLISHED", "REGISTRATION_OPEN", "REGISTRATION_CLOSED", "LIVE", "SETTLED"]
    for index, state in enumerate(states):
        for archived in (False, True):
            if archived and state not in ("DRAFT", "PUBLISHED"):
                continue  # only these two can be archived (events_event_archive_state)
            event = make_event(f"Probe {index}", f"probe-{index}-{int(archived)}", state=state)
            if archived:
                archive(event)
            Speaker.objects.filter(pk=world.speaker.pk).update(event=event)
            in_feed = get(f"{EVENTS}/{event.slug}").status_code == 200
            shown = get("/api/speakers").json()["results"][0]["event"]
            assert in_feed is (shown is not None), (state, archived)
            assert in_feed is (state != "DRAFT" and not archived), (state, archived)
    tags = {path: get(path)["ETag"] for path in (f"{EVENTS}/leakv", EVENTS, SCHEDULE)}
    Speaker.objects.filter(pk=world.speaker.pk).update(name="Renamed Speaker", event=world.v)
    assert {path: get(path)["ETag"] for path in tags} == tags
