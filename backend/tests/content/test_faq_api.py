# ruff: noqa: S101  (test assertions)
"""The FAQ Admin API and its public list: `/api/admin/faq`, `GET /api/faq` (FR-CNT-24, FR-CNT-25, FR-CNT-26;
plan §6, CS-10, CS-13 to CS-15)."""

from __future__ import annotations

import pytest
from django.test import Client

from apps.accounts.models import Role
from apps.content.models import FaqEntry
from tests.content.content_helpers import (
    FAQ,
    admin_client,
    client_for,
    make_account,
    new_faq,
    patch,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

PUBLIC = "/api/faq"


def url(row: dict) -> str:
    return f"{FAQ}/{row['id']}"


def questions() -> list[str]:
    response = Client().get(PUBLIC)
    assert response.status_code == 200, response.content
    return [row["question"] for row in response.json()["results"]]


@pytest.mark.srs("FR-CNT-24", "FR-CNT-26")
def test_an_admin_manages_an_entry_with_question_answer_keywords_category_and_order():
    """FR-CNT-24. A new entry is a draft (CS-10, FR-CNT-26).

    Mutation caught: `is_published` defaulting to true, or a field the route drops."""
    client = admin_client()
    entry = new_faq(
        client,
        question="Where do I park?",
        answer="Use **Gate 2**. See [the map](https://example.org/map).",
        keywords=["parking", "gate", "car"],
        category="Venue",
        display_order=3,
    )
    assert entry["is_published"] is False and entry["version"] == 1
    assert entry["keywords"] == ["parking", "gate", "car"] and entry["category"] == "Venue"
    assert send(client, "GET", url(entry)).json()["entry"] == entry
    edited = patch(client, url(entry), entry, is_published=True, display_order=1, category="  Venue   info ")
    assert edited.status_code == 200, edited.content
    body = edited.json()["entry"]
    assert (body["is_published"], body["display_order"], body["category"], body["version"]) == (
        True,
        1,
        "Venue info",
        2,
    )
    assert send(client, "DELETE", url(body), {"version": 2, "reason": "Outdated"}).status_code == 200
    assert not FaqEntry.objects.exists()


@pytest.mark.parametrize(
    ("keywords", "key"),
    [
        ("parking", "keywords"),
        (None, "keywords"),
        ({"a": 1}, "keywords"),
        (["x"] * 31, "keywords"),
        ([""], "keywords[0]"),
        (["   "], "keywords[0]"),
        (["ok", "y" * 51], "keywords[1]"),
        (["ok", 7], "keywords[1]"),
        (["ok", None], "keywords[1]"),
        (["a\nb"], "keywords[0]"),
        (["Parking", "ok", "parking"], "keywords[2]"),
        (["a  b", "A B"], "keywords[1]"),
    ],
)
def test_a_bad_keyword_list_names_the_path_of_the_keyword_at_fault(keywords, key):
    """CS-15. Mutation caught: any one rule removed (the entry would be stored)."""
    client = admin_client()
    body = refused(send(client, "POST", FAQ, {"question": "Q?", "answer": "A.", "keywords": keywords}))
    assert key in body["errors"], body
    assert not FaqEntry.objects.exists()


def test_keywords_are_trimmed_and_collapsed_and_keep_their_stored_order():
    client = admin_client()
    entry = new_faq(client, keywords=["  late   check in ", "Wifi", "a" * 50])
    assert entry["keywords"] == ["late check in", "Wifi", "a" * 50]
    assert new_faq(client, keywords=[])["keywords"] == []  # a draft may have none


@pytest.mark.srs("FR-CNT-26", "FR-CNT-24")
def test_an_entry_without_a_keyword_cannot_be_published_on_create_or_on_edit():
    """CS-15: the service refuses (and the CHECK, in test_content_schema.py, is the backstop).

    Mutation caught: drop the service rule (the CHECK would then answer a 500)."""
    client = admin_client()
    created = refused(send(client, "POST", FAQ, {"question": "Q?", "answer": "A.", "is_published": True}))
    assert created["errors"] == {"is_published": "Add at least one keyword before publishing."}
    draft = new_faq(client, keywords=[])
    publishing = refused(patch(client, url(draft), draft, is_published=True))
    assert publishing["errors"] == {"is_published": "Add at least one keyword before publishing."}
    both = patch(client, url(draft), draft, is_published=True, keywords=["now there is one"])
    assert both.status_code == 200 and both.json()["entry"]["is_published"] is True
    emptied = refused(patch(client, url(draft), both.json()["entry"], keywords=[]))
    assert emptied["errors"] == {"is_published": "Add at least one keyword before publishing."}
    assert FaqEntry.objects.get().keywords == ["now there is one"]


@pytest.mark.srs("FR-CNT-26")
def test_a_draft_is_hidden_until_published_and_the_display_order_reorders_the_public_list():
    """FR-CNT-26: reorderable and individually publishable.

    Mutation caught: serve drafts, or order by id instead of `display_order`."""
    client = admin_client()
    a = new_faq(client, question="A first?", display_order=1)
    b = new_faq(client, question="B second?", display_order=2)
    c = new_faq(client, question="C third?", display_order=3)
    assert questions() == []  # every entry is still a draft
    for entry in (c, a, b):  # published in an order unlike their display order
        entry.update(patch(client, url(entry), entry, is_published=True).json()["entry"])
    assert questions() == ["A first?", "B second?", "C third?"]
    reordered = patch(client, url(c), c, display_order=0)
    assert reordered.status_code == 200
    assert questions() == ["C third?", "A first?", "B second?"]
    assert patch(client, url(a), a, is_published=False).status_code == 200
    assert questions() == ["C third?", "B second?"]  # unpublished again: hidden at once


def test_the_public_list_can_be_filtered_by_category_ignoring_case():
    client = admin_client()
    for question, category in (("V1?", "Venue"), ("V2?", "venue"), ("T1?", "Tickets"), ("N1?", "")):
        entry = new_faq(client, question=question, category=category)
        patch(client, url(entry), entry, is_published=True)
    response = Client().get(PUBLIC + "?category=VENUE")
    assert sorted(r["question"] for r in response.json()["results"]) == ["V1?", "V2?"]
    assert [r["question"] for r in Client().get(PUBLIC + "?category=").json()["results"]] == ["N1?"]
    assert len(Client().get(PUBLIC).json()["results"]) == 4


@pytest.mark.parametrize(
    ("fields", "key"),
    [
        ({}, "question"),
        ({"question": "Q?"}, "answer"),
        ({"question": "  ", "answer": "A."}, "question"),
        ({"question": "q" * 301, "answer": "A."}, "question"),
        ({"question": "Q?", "answer": "   "}, "answer"),
        ({"question": "Q?", "answer": "a" * 5001}, "answer"),
        ({"question": "Q?", "answer": "A.", "category": "c" * 61}, "category"),
        ({"question": "Q?", "answer": "A.", "display_order": 100001}, "display_order"),
        ({"question": "Q?", "answer": "A.", "is_published": "true"}, "is_published"),
        ({"question": "Q?", "answer": "A.", "tags": ["x"]}, "tags"),
        ({"question": "Q?", "answer": "see [x](http://example.org)"}, "answer"),
    ],
)
def test_a_refused_value_names_its_field_and_writes_nothing(fields, key):
    client = admin_client()
    body = refused(send(client, "POST", FAQ, fields))
    assert key in body["errors"], body
    assert not FaqEntry.objects.exists()


def test_a_stale_version_is_a_409_and_a_delete_needs_a_reason_and_a_no_op_is_a_400():
    client = admin_client()
    entry = new_faq(client)
    assert patch(client, url(entry), entry, answer="New answer.").status_code == 200
    assert refused(patch(client, url(entry), entry, answer="Another."), 409)["errors"] == {
        "version": "The current version is 2."
    }
    assert refused(patch(client, url(entry), {"version": 2}, answer="New answer."))["errors"] == {}
    assert refused(send(client, "DELETE", url(entry), {"version": 2}))["errors"] == {
        "reason": "A reason is required to delete a FAQ entry."
    }
    assert FaqEntry.objects.count() == 1


def test_the_admin_list_filters_by_published_category_and_search():
    client = admin_client()
    one = new_faq(client, question="Parking?", answer="Gate two.", category="Venue")
    new_faq(client, question="Refunds?", answer="Within a week.", category="Tickets")
    patch(client, url(one), one, is_published=True)

    def listed(query: str) -> list[str]:
        response = send(client, "GET", f"{FAQ}?{query}")
        assert response.status_code == 200, response.content
        return sorted(r["question"] for r in response.json()["results"])

    assert listed("published=true") == ["Parking?"] and listed("published=false") == ["Refunds?"]
    assert listed("category=tickets") == ["Refunds?"] and listed("q=week") == ["Refunds?"]
    assert send(client, "GET", f"{FAQ}?published=2").status_code == 400


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("role", Role.values)
def test_only_an_admin_reaches_the_faq_routes(role):
    entry = new_faq(admin_client())
    client = client_for(make_account(role))
    if role == Role.ADMIN:
        assert send(client, "GET", FAQ).status_code == 200
        return
    for method, path, body in (
        ("GET", FAQ, None),
        ("POST", FAQ, {"question": "Q?", "answer": "A."}),
        ("GET", url(entry), None),
        ("PATCH", url(entry), {"version": 1, "answer": "B."}),
        ("DELETE", url(entry), {"version": 1, "reason": "x"}),
    ):
        response = send(client, method, path, body)
        assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN", (method, path)
    assert FaqEntry.objects.count() == 1


@pytest.mark.parametrize("bad", ["%00", "a%00b", "x" * 61, "%E2%80%8B", "%0A"])
def test_a_bad_category_filter_is_a_400_on_the_public_and_the_admin_list_never_a_500(bad):
    """Review H M1, B L-1: a NUL reaching PostgreSQL was a 500. At most 60 characters, no control or format
    characters, otherwise 400 with `errors.category`.

    Mutation caught: pass the raw value to the queryset (a 500 for a NUL, an unbounded value otherwise)."""
    client = admin_client()
    public = Client().get(f"{PUBLIC}?category={bad}")
    admin = send(client, "GET", f"{FAQ}?category={bad}")
    for response in (public, admin):
        assert response.status_code == 400, response.content
        assert list(response.json()["errors"]) == ["category"]
    assert Client().get(f"{PUBLIC}?category=" + "x" * 60).status_code == 200
