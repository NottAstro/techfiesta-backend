"""Fixtures for the 4.6e check-in tests."""

from __future__ import annotations

import pytest

from apps.attendance import cancellation
from tests.registrations.helpers import all_immediate


def pytest_collection_modifyitems(items):
    """Every test here signs in through the probe (the real URLconf plus the sign-in probe)."""
    for item in items:
        if "tests/attendance/" in str(item.path).replace("\\", "/"):
            item.add_marker(pytest.mark.urls("tests.security.probe_urls"))


@pytest.fixture
def plant_cancelled(monkeypatch):
    """Test-only: treat the given event ids as cancelled (the column is slice 4.6d1's, not on this branch)."""
    planted: set[int] = set()
    real_exclude = cancellation.exclude_cancelled
    monkeypatch.setattr(cancellation, "is_cancelled", lambda event: event.pk in planted)
    monkeypatch.setattr(
        cancellation, "exclude_cancelled", lambda events: real_exclude(events).exclude(pk__in=planted)
    )
    return planted.add


@pytest.fixture
def settled():
    """Every deferred trigger fires at the end of the test body, inside the rolled-back transaction."""
    yield
    all_immediate()
