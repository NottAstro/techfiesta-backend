# ruff: noqa: S101  (test assertions)
"""AT-CNT-12 and FR-API-19: changing a published event's slug needs the Admin's confirmation, with a warning
about the frontend mapping (SRS FR-API-19, FR-DATA-1; plan §3.8, §6.2; E-16, E-21; C 4.3-8)."""

from __future__ import annotations

import pytest

from apps.audit.actions import AuditAction
from apps.events import slugs
from apps.events.models import EventSlugAlias, RegisterableEvent
from tests.events.helpers import (
    EVENTS,
    admin_client,
    advance,
    audit_rows,
    create_event,
    event_url,
    ready_fields,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def patch(client, event: dict, **fields):
    return send(client, "PATCH", event_url(event["id"]), {"version": event["version"], **fields})


def published(client, slug: str) -> dict:
    return advance(client, create_event(client, slug=slug, **ready_fields()), "PUBLISHED")


def current(client, event: dict) -> dict:
    return send(client, "GET", event_url(event["id"])).json()["event"]


@pytest.mark.srs("AT-CNT-12", "FR-API-19", "FR-DATA-1")
def test_a_published_slug_change_is_refused_with_the_mapping_warning_until_confirmed_with_a_reason():
    """Mutation caught: let the change through without `confirm_slug_change`, or without a reason."""
    client = admin_client()
    event = published(client, "first-name")
    warning = refused(patch(client, event, slug="second-name"))
    assert warning["errors"] == {"slug": slugs.SLUG_WARNING} and warning["message"] == slugs.SLUG_WARNING
    assert "editorial" in warning["message"]
    assert current(client, event)["slug"] == "first-name"
    no_reason = refused(patch(client, event, slug="second-name", confirm_slug_change=True))
    assert no_reason["errors"] == {"reason": slugs.CONFIRM_REASON_MESSAGE}
    changed = patch(client, event, slug="second-name", confirm_slug_change=True, reason="Rebranded")
    assert changed.status_code == 200, changed.content
    assert changed.json()["event"]["slug"] == "second-name"
    assert RegisterableEvent.objects.get(pk=event["id"]).slug == "second-name"


@pytest.mark.srs("FR-API-19")
def test_a_confirmed_change_reserves_the_old_slug_and_records_the_confirmation_in_the_audit():
    client = admin_client()
    event = published(client, "reserved-one")
    assert (
        patch(client, event, slug="reserved-two", confirm_slug_change=True, reason="Rename").status_code
        == 200
    )
    alias = EventSlugAlias.objects.get()
    assert (alias.slug, alias.event_id, alias.retired_by_id is not None) == (
        "reserved-one",
        event["id"],
        True,
    )
    row = audit_rows(AuditAction.EVENT_CHANGED, event).filter(metadata__slug_change_confirmed=True).get()
    assert row.reason == "Rename"
    assert {"field": "slug", "before": "reserved-one", "after": "reserved-two"} in row.metadata["changes"]
    # no other event may claim the reserved slug, at create or at edit
    taken = refused(send(client, "POST", EVENTS, {"title": "Other", "slug": "reserved-one"}))
    assert taken["errors"] == {"slug": slugs.SLUG_RESERVED}
    other = create_event(client)
    assert refused(patch(client, other, slug="reserved-one"))["errors"] == {"slug": slugs.SLUG_RESERVED}


@pytest.mark.srs("FR-API-19")
def test_an_event_may_take_back_its_own_alias_and_retiring_a_slug_twice_inserts_no_second_alias_row():
    """C 4.3-8: the alias table is append-only; the insert is `ON CONFLICT DO NOTHING`."""
    client = admin_client()
    event = published(client, "alias-a")
    for slug in ("alias-b", "alias-a", "alias-c"):  # a -> b (retires a), b -> a (reclaims, retires b), a -> c
        event = current(client, event)
        response = patch(client, event, slug=slug, confirm_slug_change=True, reason="Round trip")
        assert response.status_code == 200, (slug, response.content)
    assert sorted(EventSlugAlias.objects.values_list("slug", flat=True)) == ["alias-a", "alias-b"]
    assert EventSlugAlias.objects.filter(slug="alias-a").count() == 1


def test_an_unpublished_slug_changes_freely_without_confirmation_or_an_alias():
    client = admin_client()
    event = create_event(client, slug="draft-one")
    changed = patch(client, event, slug="draft-two")
    assert changed.status_code == 200 and changed.json()["event"]["slug"] == "draft-two"
    assert not EventSlugAlias.objects.exists()
    other = create_event(client, slug="draft-one")  # a never-published slug is simply free again
    assert other["slug"] == "draft-one"


def test_confirm_slug_change_must_be_a_boolean_and_is_ignored_when_the_slug_stays():
    client = admin_client()
    event = published(client, "steady-slug")
    assert (
        "confirm_slug_change" in refused(patch(client, event, title="T", confirm_slug_change="yes"))["errors"]
    )
    same = patch(client, event, slug="steady-slug", title="Retitled")
    assert same.status_code == 200 and not EventSlugAlias.objects.exists()
