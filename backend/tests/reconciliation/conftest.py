"""Fixtures of the 4.14b1 reconciliation tests: the fake gateway, the probe payable (ACCOMMODATION flow), the
real registration payable with 4.6b's transitions stood in by probes, and the ledger's `probe` source."""

from __future__ import annotations

import pytest

from apps.ledger import releasers, sources
from apps.payments import registry
from tests.payments.conftest import _fake_gateway, advance, probe  # noqa: F401  (fixtures of the 4.5 suite)
from tests.registrations import payable_world as pw


@pytest.fixture(autouse=True)
def _probe_source_and_releaser():
    sources.register("probe", "A test-only business event")
    releasers.register("probe", releasers.default_releaser)
    yield
    releasers.unregister("probe")


@pytest.fixture
def world():
    """The real REGISTRATION_ORDER payable; 4.6b1's PAID path is a probe (an order is PAID, its reservation
    CONVERTED and its registration CONFIRMED and paid when the capture is applied)."""
    pw.LOG.clear()
    pw.install_probes()
    handler = pw.LoggingPayable()
    with registry.override({handler.target_type: handler}):
        yield pw.OrderWorld(handler)
    pw.remove_probes()
