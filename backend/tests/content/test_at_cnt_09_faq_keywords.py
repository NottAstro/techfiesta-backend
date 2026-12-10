# ruff: noqa: S101  (test assertions)
"""AT-CNT-09 (FR-CNT-25): "FAQ API called -> Returns answers and search keywords" (SRS §17; plan §12;
CS-15)."""

from __future__ import annotations

import pytest
from django.test import Client

from tests.content.content_helpers import FAQ, admin_client, new_faq, patch

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-CNT-09", "FR-CNT-25")
def test_at_cnt_09_each_published_entry_returns_its_answer_and_its_keywords_in_stored_order():
    """Team A's on-site assistant answers by keyword matching, so every row carries the answer and the keyword
    list as stored. Drafts are absent.

    Mutation caught: drop `keywords` or `answer` from a row, reorder the keywords, or serve a draft."""
    client = admin_client()
    wanted = [
        (
            "Where is the registration desk?",
            "At the **main gate**.",
            ["registration", "desk", "gate", "Check in"],
        ),
        ("Is food available?", "Yes, at the *food court*.", ["food", "lunch"]),
    ]
    for order, (question, answer, keywords) in enumerate(wanted):
        entry = new_faq(client, question=question, answer=answer, keywords=keywords, display_order=order)
        assert patch(client, f"{FAQ}/{entry['id']}", entry, is_published=True).status_code == 200
    new_faq(client, question="An unpublished draft?", answer="Not yet.", keywords=["draft"], display_order=9)

    response = Client().get("/api/faq")
    assert response.status_code == 200
    rows = response.json()["results"]
    assert response.json()["count"] == 2
    assert [(r["question"], r["answer"], r["keywords"]) for r in rows] == wanted  # stored order, not sorted
    assert all(set(r) == {"question", "answer", "keywords", "category"} for r in rows)
    assert "An unpublished draft?" not in response.content.decode()
