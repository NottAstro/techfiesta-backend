# ruff: noqa: E501  (long lines in test data and SQL text)
"""The 4.3 changes 4.6a1 adopts (CK-18, CK-20, ED-03): the archive guard, `has_registrations`, the feed's option
fields, and "no registration may open while a prerequisite is unannounced". A hidden event's title appears in no
response."""

from __future__ import annotations

import pytest

from apps.events import guards
from apps.events.models import RegisterableEvent
from tests.events.helpers import (
    admin_client,
    advance,
    create_event,
    event_url,
    ready_fields,
    refused,
    send,
)
from tests.registrations.helpers import checkout, make_event

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
SECRET = "Secret Qualifier Round"


def patch(client, event, **fields):
    return send(client, "PATCH", event_url(event["id"]), {"version": event["version"], **fields})


def go(client, event, to):
    return send(
        client,
        "POST",
        event_url(event["id"], "/transition"),
        {"to": to, "expected_state": event["state"], "reason": "Moving on"},
    )


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_has_registrations_is_true_only_while_an_active_registration_exists(shopper):
    from apps.registrations import selectors

    # other suites unregister the hook on teardown; the app registers it at start-up (apps.py ready)
    guards.register_registrations_check(selectors.event_has_registrations)
    _, client = shopper
    event = make_event()
    assert guards.has_registrations(event) is False
    assert checkout(client, [event], 10000).status_code == 201
    assert guards.has_registrations(event) is True
    from apps.registrations.models import Registration

    Registration.objects.update(
        state="VOID", voided_at=__import__("django").utils.timezone.now(), void_reason="ORDER_EXPIRED"
    )
    assert guards.has_registrations(event) is False


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_archive_is_refused_while_a_place_is_taken_or_reserved():
    admin = admin_client()
    event = make_event(state="PUBLISHED")  # published again after a reopening: still holds a place
    RegisterableEvent.objects.filter(pk=event.pk).update(places_reserved=1)
    response = send(admin, "POST", event_url(event.pk, "/archive"), {"version": 1, "reason": "Withdrawn"})
    assert "reserved places" in refused(response)["errors"]["event"]
    RegisterableEvent.objects.filter(pk=event.pk).update(places_reserved=0, places_taken=1)
    assert refused(send(admin, "POST", event_url(event.pk, "/archive"), {"version": 1, "reason": "x"}))


@pytest.mark.srs("FR-API-15", scope="infrastructure")
def test_the_public_event_gains_option_fields_in_display_order(shopper):
    _, client = shopper
    event = make_event(option_required=True, options=("Zeta", "Alpha"))
    body = client.get(f"/api/events/{event.slug}").json()["event"]
    assert body["option_required"] is True and body["options"] == [{"title": "Zeta"}, {"title": "Alpha"}]
    plain = client.get(f"/api/events/{make_event().slug}").json()["event"]
    assert plain["option_required"] is False and plain["options"] == []


@pytest.mark.srs("ED-03", scope="infrastructure")
def test_an_event_cannot_open_while_a_prerequisite_is_unannounced_and_the_title_is_never_named():
    admin = admin_client()
    prior = create_event(admin, title=SECRET, **ready_fields())  # DRAFT
    dependent = create_event(admin, **ready_fields())
    dependent = send(
        admin,
        "PATCH",
        event_url(dependent["id"]),
        {"version": dependent["version"], "eligibility": {"prior_event_ids": [prior["id"]]}},
    ).json()["event"]
    dependent = advance(admin, dependent, "PUBLISHED")
    refusal = refused(go(admin, dependent, "REGISTRATION_OPEN"))
    assert "prerequisite" in refusal["errors"]["eligibility.prior_event_ids"] and SECRET not in str(refusal)
    prior = advance(admin, prior, "PUBLISHED")
    opened = go(admin, dependent, "REGISTRATION_OPEN")
    assert opened.status_code == 200, opened.content


@pytest.mark.srs("ED-03", scope="infrastructure")
def test_an_open_event_cannot_gain_an_unannounced_prerequisite_and_one_cannot_be_archived_from_under_it():
    admin = admin_client()
    dependent = advance(admin, create_event(admin, **ready_fields()), "PUBLISHED", "REGISTRATION_OPEN")
    hidden = create_event(admin, title=SECRET)  # DRAFT
    refusal = refused(patch(admin, dependent, eligibility={"prior_event_ids": [hidden["id"]]}))
    assert list(refusal["errors"]) == ["eligibility.prior_event_ids[0]"] and SECRET not in str(refusal)
    prior = advance(admin, create_event(admin, **ready_fields()), "PUBLISHED")
    ok = patch(admin, dependent, eligibility={"prior_event_ids": [prior["id"]]})
    assert ok.status_code == 200, ok.content
    archive = send(
        admin, "POST", event_url(prior["id"], "/archive"), {"version": prior["version"], "reason": "x"}
    )
    body = refused(archive)
    assert "prerequisite of an event that has opened" in body["errors"]["event"]
    assert RegisterableEvent.objects.get(pk=prior["id"]).archived_at is None
