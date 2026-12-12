"""Fixtures for the 4.7b1 announcement tests: a DRAFT event (not public) and a PUBLISHED one (public)."""

from __future__ import annotations

import pytest

from apps.events.models import RegisterableEvent
from tests.events.helpers import advance, create_event, ready_fields
from tests.festival.fest_helpers import admin_client


@pytest.fixture
def event_client():
    return admin_client()


@pytest.fixture
def event(event_client) -> RegisterableEvent:
    """A DRAFT event: not publicly visible."""
    body = create_event(event_client, **ready_fields())
    return RegisterableEvent.objects.get(pk=body["id"])


@pytest.fixture
def public_event(event_client) -> RegisterableEvent:
    """A PUBLISHED event: publicly visible."""
    body = create_event(event_client, **ready_fields())
    advance(event_client, body, "PUBLISHED")
    return RegisterableEvent.objects.get(pk=body["id"])
