"""Fixtures for the 4.4a ledger tests: the `probe` source type and its default releaser (plan review Lows:
releasers fail closed, so the default one is registered only here)."""

from __future__ import annotations

import pytest

from apps.ledger import releasers, sources


@pytest.fixture(autouse=True)
def _probe_source_and_releaser():
    sources.register("probe", "A test-only business event")
    releasers.register("probe", releasers.default_releaser)
    yield
    releasers.unregister("probe")
