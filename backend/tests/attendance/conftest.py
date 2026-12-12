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


@pytest.fixture(autouse=True)
def _no_planted_cancellations():
    cancellation.planted_cancellations.clear()
    yield
    cancellation.planted_cancellations.clear()


@pytest.fixture
def settled():
    """Every deferred trigger fires at the end of the test body, inside the rolled-back transaction."""
    yield
    all_immediate()
