# ruff: noqa: S101  (test assertions)
"""RL-26 (4.6e B-4): a TEAM event cannot transition `REGISTRATION_CLOSED -> LIVE` before `roster_lock_at`,
and `roster_lock_at` cannot be edited from `LIVE` onward (slice 4.6d2)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.events.models import EventState, RegisterableEvent
from tests.events.helpers import (
    admin_client,
    advance,
    create_event,
    event_url,
    go,
    moment,
    ready_fields,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

S = EventState


@pytest.mark.srs("FR-CFG-16", "FR-TEAM-40", "FR-TEAM-42", scope="infrastructure")
def test_team_event_cannot_go_live_until_roster_lock_has_passed_and_lock_frozen_when_live():
    client = admin_client()
    team_fields = ready_fields(
        participation_mode="TEAM",
        min_team_size=2,
        max_team_size=4,
        roster_lock_at=moment(2),
    )
    event = advance(
        client,
        create_event(client, **team_fields),
        S.PUBLISHED,
        S.REGISTRATION_OPEN,
        S.REGISTRATION_CLOSED,
    )

    blocked = refused(go(client, event, S.LIVE))
    assert "roster lock" in blocked["errors"]["to"].lower()

    # Move roster_lock_at into the past via PATCH (allowed in REGISTRATION_CLOSED).
    past = (timezone.now() - timedelta(minutes=1)).isoformat()
    patched = send(
        client,
        "PATCH",
        event_url(event["id"]),
        {"version": event["version"], "roster_lock_at": past},
    )
    assert patched.status_code == 200, patched.content
    event = patched.json()["event"]

    live = advance(client, event, S.LIVE)
    assert live["state"] == S.LIVE

    # From LIVE onward, editing roster_lock_at on a TEAM event is refused.
    res = send(
        client,
        "PATCH",
        event_url(live["id"]),
        {"version": live["version"], "roster_lock_at": moment(1)},
    )
    assert res.status_code == 400 and "roster_lock_at" in res.json()["errors"]


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_solo_event_moves_to_live_freely_even_with_future_end():
    client = admin_client()
    solo = advance(
        client,
        create_event(client, **ready_fields()),
        S.PUBLISHED,
        S.REGISTRATION_OPEN,
        S.REGISTRATION_CLOSED,
        S.LIVE,
    )
    assert solo["state"] == S.LIVE
    assert RegisterableEvent.objects.get(pk=solo["id"]).roster_lock_at is None
