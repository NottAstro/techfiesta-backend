"""Fixtures for the 4.13a accommodation tests: the payments clock and the fake gateway the contract suite
needs (the same two fixtures `tests/payments/conftest.py` provides to its own tests)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.payments import clock
from apps.payments.adapters import fake_simulator as sim


@pytest.fixture(autouse=True)
def _fake_gateway():
    sim.reset()
    yield
    sim.reset()


@pytest.fixture
def advance(monkeypatch):
    """Move the database clock the payments code reads (`clock.now()`) forward: `advance(seconds)`. The
    accommodation hold itself is judged by `apps.accommodation.clock.instant`, patched where a test needs
    it."""
    real = clock.now
    offset = {"seconds": 0.0}
    monkeypatch.setattr(clock, "now", lambda: real() + timedelta(seconds=offset["seconds"]))

    def move(seconds: float) -> None:
        offset["seconds"] = seconds

    return move
