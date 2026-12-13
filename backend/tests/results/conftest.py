"""Fixtures for the 4.6f results tests."""

from __future__ import annotations

import pytest

from apps.ledger import corrections, sources
from tests.registrations.helpers import all_immediate

if not sources.is_registered("probe"):
    sources.register("probe", "A test posting (tests/results)")


def pytest_collection_modifyitems(items):
    """Every test here signs in through the probe (the real URLconf plus the sign-in probe)."""
    for item in items:
        if "tests/results/" in str(item.path).replace("\\", "/"):
            item.add_marker(pytest.mark.urls("tests.security.probe_urls"))


@pytest.fixture
def with_reverse_linked(monkeypatch):
    """Install the test double of 4.6d1's `reverse_linked` onto `corrections` when the branch has none (it is
    4.6d1's function: see `reverse_linked_double.py`). With the real function present this does nothing."""
    if hasattr(corrections, "reverse_linked"):
        yield
        return
    from tests.results import reverse_linked_double as double

    for name in ("Authority", "Reversed", "ReversalPending", "reverse_linked"):
        monkeypatch.setattr(corrections, name, getattr(double, name), raising=False)
    yield


@pytest.fixture
def settled():
    """Every deferred trigger fires at the end of the test body, inside the rolled-back transaction."""
    yield
    all_immediate()
