# ruff: noqa: E501  (long lines in test data and SQL text)
"""Fixtures for the 4.6a1 registration tests."""

from __future__ import annotations

import pytest

from tests.registrations.helpers import all_immediate, client_for, make_participant


@pytest.fixture
def shopper():
    """An ACTIVE NMIMS participant and a signed-in client (real middleware, CSRF enforced)."""
    account = make_participant()
    return account, client_for(account)


@pytest.fixture
def settled():
    """Every deferred trigger fires at the end of the test body, inside the rolled-back transaction."""
    yield
    all_immediate()


# The payments fixtures the payable contract suite needs: a clean fake gateway and a movable payments clock.
from tests.payments.conftest import _fake_gateway, advance  # noqa: E402, F401


@pytest.fixture
def team_on(monkeypatch):
    """4.6c1 review M-3: the TEAM line of the checkout is off in code until 4.6d; these tests switch it on."""
    from apps.registrations import features

    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)
