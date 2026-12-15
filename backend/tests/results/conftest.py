"""Fixtures for the 4.6f results tests."""

from __future__ import annotations

import pytest

from apps.ledger import sources
from tests.registrations.helpers import all_immediate

if not sources.is_registered("probe"):
    sources.register("probe", "A test posting (tests/results)")


def pytest_collection_modifyitems(items):
    """Every test here signs in through the probe (the real URLconf plus the sign-in probe)."""
    for item in items:
        if "tests/results/" in str(item.path).replace("\\", "/"):
            item.add_marker(pytest.mark.urls("tests.security.probe_urls"))


@pytest.fixture
def settled():
    """Every deferred trigger fires at the end of the test body, inside the rolled-back transaction."""
    yield
    all_immediate()


@pytest.fixture
def team_on(monkeypatch):
    """Enable team checkout inside the test scope only (TEAM_CHECKOUT_ENABLED stays False in production)."""
    from apps.registrations import features

    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)
