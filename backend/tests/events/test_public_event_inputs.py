# ruff: noqa: S101  (test assertions)
"""Inputs of the public event routes: aliases, slugs, paging, unknown parameters and the shared limit (slice
4.2b plan §4.4, §4.5, EF-9, EF-11, EF-13; review L-2, L-3).

Nothing here may give a 500. DRF answers `?format=` and a bad `Accept` in content negotiation, before the view
and before `public_json`'s guard, so those two errors carry DRF's own headers (not `no-store`); every other
refusal below leaves through `public_json` with `Cache-Control: no-store`. `page=last` is valid."""

from __future__ import annotations

import ast
import inspect
import textwrap
from urllib.parse import unquote

import pytest
from django.urls import resolve

from apps.events import views
from apps.festival.models import PlatformSettings
from tests.events.public_helpers import (
    EVENTS,
    SCHEDULE,
    alias,
    get,
    make_category,
    make_event,
    raise_read_limit,
)

pytestmark = pytest.mark.django_db

UNKNOWN = "no-such-event"


@pytest.fixture(autouse=True)
def _reads():
    raise_read_limit()


@pytest.fixture
def events():
    category = make_category("Inputs")
    return [make_event(f"Input {n}", f"input-{n}", category=category) for n in range(3)]


@pytest.mark.srs("FR-API-19", "FR-API-13")
def test_an_alias_gives_200_with_the_current_slug_the_same_bytes_and_the_same_etag(events):
    """EF-9: no redirect. A retired slug answers with the same body as the current one (the current slug
    inside), so a bookmark keeps working and a cache keeps one entry.

    Mutation caught: a redirect, a 404 for an alias, or the old slug shown in the body."""
    alias(events[0], "input-old-name")
    current, retired = get(f"{EVENTS}/input-0"), get(f"{EVENTS}/input-old-name")
    assert retired.status_code == 200 and retired.content == current.content
    assert retired["ETag"] == current["ETag"]
    assert retired.json()["event"]["slug"] == "input-0"


@pytest.mark.srs("FR-API-13", scope="infrastructure")
@pytest.mark.parametrize("slug", ["ABC", "a_b", "a--b", "-a", "a-", "a" * 81, "A" * 5])
def test_a_slug_the_converter_accepts_but_the_pattern_refuses_is_the_public_404_never_a_500(slug):
    """L-3: the `slug` converter lets these through (capitals, an underscore, a double or edge hyphen, 81
    characters); `slugs.parse` then refuses them, and the answer is the unknown-slug 404 with `no-store`.

    Mutation caught: the parse failure left uncaught (a 500), or answered as a 400 that tells a probe the
    slug's shape is wrong."""
    unknown = get(f"{EVENTS}/{UNKNOWN}")
    response = get(f"{EVENTS}/{slug}")
    assert response.status_code == 404, slug
    assert response.content == unknown.content and response["Cache-Control"] == "no-store"
    assert response.json()["code"] == "NOT_FOUND"


@pytest.mark.srs("FR-API-13", scope="infrastructure")
@pytest.mark.parametrize("tail", ["a.b", "%00", "a%00b", "%2F", "a%2Fb", "%E2%80%AE", "a%20b"])
def test_characters_outside_the_converter_get_the_catch_all_404_never_a_500(tail):
    """§4.5: they never reach the route, so never SQL: the path resolves to the `/api` catch-all and the
    answer is the catch-all's, byte for byte, with its headers.

    Mutation caught: a route pattern wide enough (`<str:slug>`) to pass a dot, a NUL or a slash to the view
    (the path would resolve to `public-event` and answer with the event 404's message)."""
    assert resolve(unquote(f"{EVENTS}/{tail}")).view_name == "api-not-found", tail
    catch_all = get("/api/nowhere-at-all")
    response = get(f"{EVENTS}/{tail}")
    assert response.status_code == 404 and response.content == catch_all.content, tail
    assert response["Content-Type"] == catch_all["Content-Type"]
    assert response.get("Cache-Control") == catch_all.get("Cache-Control")


@pytest.mark.srs("FR-API-7", scope="infrastructure")
@pytest.mark.parametrize("page", ["0", "1.5", "abc", "-1", "99", "\x00", "1\x00", " "])
def test_a_bad_or_past_the_end_page_is_the_404_of_the_paginator_with_no_store(page, events):
    """§4.5: DRF's own refusal, answered through `public_json` (`no-store`). A NUL never reaches SQL.

    Mutation caught: a page value that reaches the database, or an error answered without `no-store`."""
    response = get(EVENTS, {"page": page})
    assert response.status_code == 404, repr(page)
    assert response["Cache-Control"] == "no-store" and response.json()["ok"] is False


@pytest.mark.srs("FR-API-7", scope="infrastructure")
def test_the_last_page_is_valid(events):
    """L-2: `page=last` answers 200 with the final page; page 1 of a non-empty list is a 200."""
    last = get(EVENTS, {"page": "last", "page_size": 2}).json()
    assert [r["slug"] for r in last["results"]] == ["input-2"] and last["next"] is None
    assert get(EVENTS, {"page": "1"}).status_code == 200


@pytest.mark.srs("FR-API-7", scope="infrastructure")
def test_an_empty_festival_lists_nothing_with_a_200():
    body = get(EVENTS).json()
    assert body["count"] == 0 and body["results"] == [] and body["exhibits"] == []


@pytest.mark.srs("FR-API-7", scope="infrastructure")
@pytest.mark.parametrize("size", ["abc", "0", "-3", "1.5", "\x00", ""])
def test_a_malformed_page_size_is_the_default(size, events):
    """§4.5: malformed or at most 0 gives the default (all three events here; never an error). The 500 cap is
    not tested: it would need 501 rows.

    Mutation caught: a malformed page size that raises or is taken as a size."""
    response = get(EVENTS, {"page_size": size})
    assert response.status_code == 200 and len(response.json()["results"]) == 3


@pytest.mark.srs("FR-API-13", scope="infrastructure")
def test_unknown_parameters_are_ignored_and_never_read_on_a_single_page(events):
    """EF-11, L-2: there are no filters. On a single page any other parameter leaves the body and the ETag as
    they were (across pages the `next` link would carry it, so the claim is limited to one page).

    Mutation caught: a filter added by reading `exhibit`, `q`, `category` or `state` from the query."""
    for path in (EVENTS, f"{EVENTS}/input-1", SCHEDULE):
        base = get(path)
        assert base.status_code == 200
        for params in (
            {"exhibit": "nope", "q": "zzz", "category": "9", "state": "DRAFT"},
            {"v": "123456"},
            {"event": "input-2", "kind": "JUDGE"},
            {"q": "\x00"},
        ):
            again = get(path, params)
            assert again.status_code == 200 and again.content == base.content, (path, params)
            assert again["ETag"] == base["ETag"]


@pytest.mark.srs("FR-API-13", scope="infrastructure")
def test_format_and_accept_are_answered_by_drf_before_the_view_and_never_with_a_500(events):
    """L-2: `?format=` and an unusable `Accept` fail in content negotiation (404 and 406). These two carry
    DRF's headers. A usable `format` and `Accept` give the normal body.

    Mutation caught: a negotiation error turned into a 500 by the public helpers."""
    assert get(EVENTS, {"format": "xml"}).status_code == 404
    assert get(EVENTS, HTTP_ACCEPT="text/html").status_code == 406
    assert get(EVENTS, {"format": "json"}).status_code == 200
    assert get(EVENTS, HTTP_ACCEPT="application/json").status_code == 200
    assert get(EVENTS, HTTP_ACCEPT="*/*").status_code == 200


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_the_three_routes_spend_the_one_shared_json_read_scope(events):
    """EF-13: no new scope and no new setting. With `public_reads_per_ip=3`, one read of each new route
    spends the JSON scope, so `/api/faq` (a 4th JSON read) is 429 `RATE_LIMITED` with `no-store`.

    Mutation caught: a route that moves to the image scope or bypasses the helper (it would not spend the
    shared count)."""
    PlatformSettings.objects.filter(pk=1).update(public_reads_per_ip=3)
    for path in (EVENTS, f"{EVENTS}/input-0", SCHEDULE):
        assert get(path).status_code == 200, path
    limited = get("/api/faq")
    assert limited.status_code == 429 and limited.json()["code"] == "RATE_LIMITED"
    assert limited["Cache-Control"] == "no-store" and limited["Retry-After"].isdigit()


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_a_malformed_slug_is_answered_after_the_rate_limit_not_before_it():
    """§4.5: the slug check runs inside the build, after the limit, so a probe cannot get free answers.

    Mutation caught: the slug refused before the limit is counted."""
    PlatformSettings.objects.filter(pk=1).update(public_reads_per_ip=1)
    assert get(f"{EVENTS}/ABC").status_code == 404
    assert get(f"{EVENTS}/ABC").status_code == 429


PUBLIC_VIEWS = [views.PublicEventListView, views.PublicEventDetailView, views.PublicScheduleView]


@pytest.mark.srs("FR-API-10", scope="infrastructure")
@pytest.mark.parametrize("view", PUBLIC_VIEWS, ids=lambda v: v.__name__)
def test_the_public_views_carry_no_docstring_because_options_publishes_it(view):
    """TD-36, EF-1: DRF's OPTIONS shows a view's docstring to an anonymous caller.

    Mutation caught: a docstring added to a public view or its `get`."""
    assert view.__doc__ is None and view.get.__doc__ is None


@pytest.mark.srs("FR-API-10", scope="infrastructure")
@pytest.mark.parametrize("view", PUBLIC_VIEWS, ids=lambda v: v.__name__)
def test_a_public_get_touches_no_orm_outside_the_closure_passed_to_public_json(view):
    """EF-14: the `get` is one `return public_json(request, <closure>)`, and the closure calls only
    `feed`. So nothing is read before the rate limit, outside the snapshot.

    Mutation caught: a query placed in `get` before or beside the helper."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(view.get)))
    function = tree.body[0]
    assert isinstance(function, ast.FunctionDef)
    assert len(function.body) == 1 and isinstance(function.body[0], ast.Return)
    call = function.body[0].value
    assert isinstance(call, ast.Call) and getattr(call.func, "id", None) == "public_json"
    assert isinstance(call.args[0], ast.Name) and call.args[0].id == "request"
    for node in ast.walk(call.args[1]):
        if isinstance(node, ast.Attribute):
            assert "objects" not in ast.unparse(node), ast.unparse(node)
    called = {
        n.func.value.id
        for n in ast.walk(call.args[1])
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    }
    assert called <= {"feed"}
