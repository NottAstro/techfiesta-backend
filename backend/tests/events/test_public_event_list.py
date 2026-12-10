# ruff: noqa: S101  (test assertions)
"""The public event list: order, paging and query count (SRS FR-API-7, FR-API-13; slice 4.2b plan §4.3,
EF-8)."""

from __future__ import annotations

from urllib.parse import urlparse

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from tests.events.public_helpers import (
    EVENTS,
    add_slot,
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

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _reads():
    raise_read_limit()


@pytest.mark.srs("FR-API-7", "FR-API-13")
def test_the_list_is_ordered_by_exhibit_then_title_then_slug_with_unattached_events_last():
    """§4.3: exhibit display order, exhibit title, exhibit slug (events without an exhibit last), then the
    event's title, then its slug. Titles and slugs sort in opposite directions, each tie-break step has a tie
    whose next key would decide the other way, and the rows are inserted in reverse of the expected order.

    Mutation caught (each changes the expected sequence below): the exhibit display order dropped (the
    "Zulu" exhibit would move after "Alpha"); the exhibit title dropped (slug order bbb, ccc, yyy, zzz would
    replace Alpha, Mike, Same); the exhibit slug dropped (the two "Same" exhibits would fall to their events'
    titles, Aardvark before Badger); the event title dropped (slug aa-beta would precede zz-alpha); the event
    slug dropped (the two "Alpha" events would keep their insertion order, zz before aa); unattached events
    sorted before attached ones."""
    category = make_category("Order")
    exhibits = {
        # (display order, title, slug): the slug order is the opposite of the title order
        "zulu": make_exhibit("Zulu", "aaa", display_order=1),
        "alpha": make_exhibit("Alpha", "zzz", display_order=5),
        "mike": make_exhibit("Mike", "bbb", display_order=5),
        "same_c": make_exhibit("Same", "ccc", display_order=5),
        "same_y": make_exhibit("Same", "yyy", display_order=5),
    }
    plan = [  # (title, slug, exhibit) in the expected order
        ("Alpha", "aa-alpha", "zulu"),  # same title as the next: the slug decides
        ("Alpha", "zz-alpha", "zulu"),
        ("Beta", "aa-beta", "zulu"),  # a later title with an earlier slug than zz-alpha
        ("In Alpha", "in-alpha", "alpha"),
        ("In Mike", "in-mike", "mike"),
        ("Badger", "in-same-c", "same_c"),  # same exhibit title: the exhibit slug (ccc) decides, not Aardvark
        ("Aardvark", "in-same-y", "same_y"),
        ("Loose A", "zz-loose-a", None),
        ("Loose B", "aa-loose-b", None),
    ]
    for title, slug, key in reversed(plan):
        make_event(title, slug, category=category, parent_exhibit=exhibits[key] if key else None)
    body = get(EVENTS).json()
    assert [r["slug"] for r in body["results"]] == [slug for _, slug, _ in plan]
    assert body["count"] == len(plan)
    # The exhibits array: display order, then title (the slugs read bbb < ccc < yyy < zzz would differ).
    assert [e["title"] for e in body["exhibits"]] == ["Zulu", "Alpha", "Mike", "Same", "Same"]
    assert body["exhibits"][0]["slug"] == "aaa" and body["exhibits"][1]["slug"] == "zzz"
    assert set(body["exhibits"][0]) == {"slug", "title", "description"}


@pytest.mark.srs("FR-API-7")
def test_paging_keeps_a_stable_count_and_the_same_exhibits_on_every_page():
    """FR-API-7: `count` is the total on every page and the pages partition the rows. `exhibits` covers every
    visible exhibit on each page, not just the page's own.

    Mutation caught: a count of the page, an exhibit list limited to the page's events, rows repeated or lost
    across pages."""
    category = make_category("Paged")
    for n in range(5):
        make_event(
            f"Paged {n}",
            f"paged-{n}",
            category=category,
            parent_exhibit=make_exhibit(f"Hall {n}", f"hall-{n}", display_order=n),
        )
    slugs, exhibits, url = [], [], f"{EVENTS}?page_size=2"
    while url:
        parsed = urlparse(url)
        body = Client().get(parsed.path, dict(p.split("=") for p in parsed.query.split("&"))).json()
        assert body["count"] == 5 and len(body["results"]) <= 2
        slugs += [r["slug"] for r in body["results"]]
        exhibits.append(body["exhibits"])
        url = body["next"]
    assert slugs == [f"paged-{n}" for n in range(5)]
    assert len(exhibits) == 3 and all(e == exhibits[0] for e in exhibits)
    assert [e["slug"] for e in exhibits[0]] == [f"hall-{n}" for n in range(5)]


@pytest.mark.srs("FR-API-7")
def test_the_default_page_holds_every_event_and_page_size_pages():
    """CS-6: the default page holds all three events (the 500 cap itself is not tested: it would need 501
    rows). Mutation caught: a default page size of 1 or 2, or `page_size` ignored."""
    category = make_category("Cap")
    for n in range(3):
        make_event(f"Cap {n}", f"cap-{n}", category=category)
    assert len(get(EVENTS).json()["results"]) == 3
    assert get(EVENTS, {"page_size": 1}).json()["next"] is not None


def _decorate(index: int, category) -> None:
    """One event with every related row the payload reads: an exhibit, a slot, a campus and a prerequisite."""
    prior = make_event(f"Prior {index}", f"prior-{index}", category=category)
    event = make_event(
        f"Decorated {index}",
        f"decorated-{index}",
        category=category,
        parent_exhibit=make_exhibit(f"Deco {index}", f"deco-{index}"),
    )
    add_slot(event, 1, "10:00", "11:00", f"Hall {index}", None)
    eligible_campuses(event, make_campus(f"Campus {index}"))
    require(event, prior)


def _queries(path: str) -> int:
    client = Client()
    with CaptureQueriesContext(connection) as captured:
        response = client.get(path)
    count = len(captured)  # read at once, before anything else touches the connection
    assert response.status_code == 200
    return count


@pytest.mark.srs("FR-API-13", scope="infrastructure")
def test_the_query_count_does_not_grow_with_the_number_of_events():
    """EF-8, §8: bulk reads and `select_related` keep it constant: the same number of queries for 1 and 25
    events (each with an exhibit, a slot, a campus and a prerequisite), for the list and the schedule.

    Mutation caught: a per-event query (the exhibit, category, slots, campuses or prerequisites read in a
    loop)."""
    festival(days=1)
    category = make_category("Counted")
    _decorate(0, category)
    for path in (EVENTS, "/api/schedule"):
        get(path)  # warm-up: one-time work (a lazy cache fill) must not count against the first measurement
    one = {path: _queries(path) for path in (EVENTS, "/api/schedule")}
    for index in range(1, 25):
        _decorate(index, category)
    assert get(EVENTS).json()["count"] == 50  # 25 decorated and 25 prerequisites
    many = {path: _queries(path) for path in (EVENTS, "/api/schedule")}
    assert many == one
