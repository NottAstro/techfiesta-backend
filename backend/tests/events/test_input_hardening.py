# ruff: noqa: S101  (test assertions)
"""4.3 security review L-1: control characters in a reason or a list search are a 400 on that field, never a
500 (PostgreSQL refuses NUL in text)."""

from __future__ import annotations

import pytest

from tests.events.helpers import EVENTS, EXHIBITS, admin_client, create_event, go, ready_fields

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

NUL = chr(0)


@pytest.mark.parametrize("bad", [NUL, chr(0x1B), chr(0x202E)])
def test_a_reason_with_a_control_character_is_refused_on_reason(bad):
    """Mutation caught: drop the control-character check in `validation.reason` (NUL would be a 500)."""
    client = admin_client()
    event = create_event(client, **ready_fields())
    response = go(client, event, "PUBLISHED", reason="Publish" + bad)
    assert response.status_code == 400, response.content
    assert "reason" in response.json()["errors"]


def test_a_reason_may_span_lines():
    client = admin_client()
    event = create_event(client, **ready_fields())
    assert (
        go(client, event, "PUBLISHED", reason="Line one" + chr(10) + chr(9) + "line two").status_code == 200
    )


@pytest.mark.parametrize("path", [EVENTS, EXHIBITS])
@pytest.mark.parametrize("term", ["a" + NUL, "x" * 101])
def test_a_list_search_with_a_control_character_or_over_100_characters_is_refused_on_q(path, term):
    """Mutation caught: pass `q` to `icontains` unchecked."""
    response = admin_client().get(path, {"q": term})
    assert response.status_code == 400, response.content
    assert "q" in response.json()["errors"]


@pytest.mark.parametrize("path", [EVENTS, EXHIBITS])
def test_an_ordinary_search_still_works(path):
    assert admin_client().get(path, {"q": "  relay  "}).status_code == 200
