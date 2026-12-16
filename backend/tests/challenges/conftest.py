"""Fixtures for the 4.9 challenge tests. Synthetic data only."""

from __future__ import annotations

import pytest

from tests.challenges.world import PoolWorld


@pytest.fixture
def world(db):
    return PoolWorld()
