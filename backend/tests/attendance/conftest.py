"""Fixtures for the 4.6e check-in tests."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.events.models import RegisterableEvent
from tests.festival.fest_helpers import make_account
from tests.registrations.helpers import all_immediate


def pytest_collection_modifyitems(items):
    """Every test here signs in through the probe (the real URLconf plus the sign-in probe)."""
    for item in items:
        if "tests/attendance/" in str(item.path).replace("\\", "/"):
            item.add_marker(pytest.mark.urls("tests.security.probe_urls"))


@pytest.fixture
def plant_cancelled(monkeypatch):
    """Cancel an event for real: the marker columns of 4.6d1 (`events.cancelled_at` and its two companions),
    set
    directly so a test can cancel an event without running the cascade."""

    def plant(event_pk: int) -> None:
        RegisterableEvent.objects.filter(pk=event_pk).update(
            cancelled_at=timezone.now(), cancelled_by=make_account(Role.ADMIN), cancel_reason="Test"
        )

    return plant


@pytest.fixture
def settled():
    """Every deferred trigger fires at the end of the test body, inside the rolled-back transaction."""
    yield
    all_immediate()
