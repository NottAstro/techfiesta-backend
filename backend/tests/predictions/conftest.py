"""Fixtures for the 4.10 prediction tests: no FR-PRD-14 checker leaks between tests."""

from __future__ import annotations

import pytest

from apps.ledger import sources
from apps.predictions import eligibility


def pytest_collection_modifyitems(items):
    """Every test here may sign in through the probe (events are made through the real API)."""
    for item in items:
        if "tests/predictions/" in str(item.path).replace("\\", "/"):
            item.add_marker(pytest.mark.urls("tests.security.probe_urls"))


@pytest.fixture(autouse=True)
def _probe_source():
    """The ledger helpers (`credit`, `hold`) post with the test-only `probe` source type."""
    sources.register("probe", "A test-only business event")


@pytest.fixture(autouse=True)
def _no_registration_checker():
    eligibility.clear_checker()
    yield
    eligibility.clear_checker()
