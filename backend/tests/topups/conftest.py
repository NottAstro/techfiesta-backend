# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""Fixtures for the 4.11a top-up tests: a clean fake gateway, the one clock hook, and the probe URLconf."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.ledger import clock as ledger_clock
from apps.payments import clock as payments_clock
from apps.payments.adapters import fake_simulator as sim


def pytest_collection_modifyitems(items):
    """Every test here may sign in through the probe (the real API is driven with a real session)."""
    for item in items:
        if "tests/topups/" in str(item.path).replace("\\", "/"):
            item.add_marker(pytest.mark.urls("tests.security.probe_urls"))


@pytest.fixture(autouse=True)
def _fake_gateway():
    sim.reset()
    yield
    sim.reset()


@pytest.fixture
def advance(monkeypatch):
    """One clock hook that moves BOTH database clocks the code reads (adoption L-1): the payments clock
    (`payments.clock.now`) and the ledger's posting instant (`ledger.clock.posting_instant`, the session's
    instant). `advance(seconds)` sets the offset from the real clock; a test never edits an immutable column."""
    real_payments, real_ledger = payments_clock.now, ledger_clock.posting_instant
    offset = {"seconds": 0.0}
    monkeypatch.setattr(payments_clock, "now", lambda: real_payments() + timedelta(seconds=offset["seconds"]))
    monkeypatch.setattr(
        ledger_clock, "posting_instant", lambda: real_ledger() + timedelta(seconds=offset["seconds"])
    )

    def move(seconds: float) -> None:
        offset["seconds"] = seconds

    return move
