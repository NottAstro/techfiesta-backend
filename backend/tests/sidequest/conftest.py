"""Fixtures for the 4.8a SideQuest tests: the SideQuest clock pinned to an IST instant (default Day 1, 10:00),
and an in-memory rate-limit store so a lookup limit can be exercised."""

from __future__ import annotations

import pytest

from apps.sidequest import clock
from tests.sidequest.world import World, ist


@pytest.fixture(autouse=True)
def at(monkeypatch):
    """`at(day, hour, minute)` moves the SideQuest clock; the default is Day 1 at 10:00 IST."""
    state = {"moment": ist(1, 10, 0)}
    monkeypatch.setattr(clock, "instant", lambda: state["moment"])

    def move(day: int = 1, hour: int = 10, minute: int = 0):
        state["moment"] = ist(day, hour, minute)

    return move


@pytest.fixture
def world(db):
    return World()


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    """Result files land in this test's own directory (4.8b), never in a shared one."""
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")
    return tmp_path / "private-media"
