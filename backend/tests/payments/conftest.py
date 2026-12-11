"""Fixtures for the 4.5 payments tests: the probe tables, the stub payable and a clean fake gateway.

The race suite does not load this file (`tests_committed/conftest.py` is separate), so the race module builds
its own fixtures from `tests/payments/stub.py`."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.payments import clock, registry
from apps.payments.adapters import fake_simulator as sim
from tests.payments import stub


@pytest.fixture(autouse=True)
def _fake_gateway():
    sim.reset()
    yield
    sim.reset()


@pytest.fixture
def probe(db):
    """The probe tables, and the stub registered as the `ACCOMMODATION_APPLICATION` payable."""
    stub.create_probe_tables()
    handler = stub.StubPayable()
    with registry.override({stub.TARGET_TYPE: handler}):
        yield handler


@pytest.fixture
def advance(monkeypatch):
    """Move the database clock the payments code reads (`clock.now()`) forward: `advance(seconds)`. The
    payments code judges every deadline by that one function, so a test never edits an immutable column."""
    real = clock.now
    offset = {"seconds": 0.0}
    monkeypatch.setattr(clock, "now", lambda: real() + timedelta(seconds=offset["seconds"]))

    def move(seconds: float) -> None:
        offset["seconds"] = seconds

    return move
