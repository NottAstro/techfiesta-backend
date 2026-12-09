# ruff: noqa: S101  (test assertions)
"""AT-CFG-01: search the codebase for hardcoded events, fees, team sizes or capacities -> none found; all from
configuration (SRS FR-CFG-1; plan §12 AT-CFG-01)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings

from apps.events.models import RegisterableEvent

pytestmark = pytest.mark.django_db

# SRS §4.1's context list: last year's events, kept only as demonstration placeholders.
PLACEHOLDERS = (
    "Treasure Hunt",
    "Pitch Your Own App",
    "CineTech",
    "Deep Fake Hisence",
    "Tower of Stability",
    "Code Vyuh 26",
    "Tech Arena",
    "Code Relay",
    "Drone-O-Mania",
    "Robotics",
    "Aspire Quest",
)
APPS_DIR = Path(settings.BASE_DIR) / "apps"
PORTAL_SRC = Path(settings.BASE_DIR).parent / "admin-portal" / "src"
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".css", ".html"}


def _source_files(root: Path):
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in SOURCE_SUFFIXES:
            continue
        parts = [part.lower() for part in path.relative_to(root).parts]
        if any("test" in part or part in {"__pycache__", "node_modules"} for part in parts):
            continue  # tests may name anything; the rule is about shipped source
        yield path


@pytest.mark.srs("AT-CFG-01", "FR-CFG-1")
def test_no_placeholder_event_name_appears_in_non_test_source_ignoring_case():
    """(a) Mutation caught: seed a placeholder event name into a default, a label or a fixture."""
    pattern = re.compile("|".join(re.escape(name) for name in PLACEHOLDERS), re.IGNORECASE)
    found = []
    for root in (APPS_DIR, PORTAL_SRC):
        if not root.exists():
            continue
        for path in _source_files(root):
            if pattern.search(path.read_text(encoding="utf-8", errors="ignore")):
                found.append(str(path.relative_to(root.parent)))
    assert found == []


@pytest.mark.srs("AT-CFG-01", "FR-CFG-1")
def test_no_migration_writes_to_an_events_table():
    """(b) The migrations create structure only (AT-CFG-01: nothing is seeded)."""
    for path in (APPS_DIR / "events" / "migrations").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"insert\s+into", text, re.IGNORECASE), path.name
        assert not re.search(r"\.objects\.(create|bulk_create|get_or_create|update_or_create)\(", text), (
            path.name
        )
        assert "get_model(" not in text, path.name  # no data migration reads or writes the models


@pytest.mark.srs("AT-CFG-01", "FR-CFG-1")
def test_model_defaults_are_neutral():
    """(c) A bare event is FREE, uncapped, SOLO, with no team size and no coin reward."""
    event = RegisterableEvent()
    assert (event.fee_type, event.fee_amount, event.capacity_limit) == ("FREE", 0, None)
    assert (event.participation_mode, event.min_team_size, event.max_team_size) == ("SOLO", None, None)
    assert (event.base_coin_reward, event.winner_coin_reward, event.places_taken, event.places_reserved) == (
        0,
        0,
        0,
        0,
    )
    assert (event.state, event.registration_opens_at, event.registration_closes_at) == ("DRAFT", None, None)
    field = RegisterableEvent._meta.get_field
    assert (field("fee_amount").db_default, field("participation_mode").db_default) == (
        0,
        "SOLO",
    )  # and in the database


@pytest.mark.srs("AT-CFG-01", "FR-CFG-1")
def test_a_fresh_database_has_no_event_exhibit_slot_or_assignment():
    """(d) Mutation caught: a migration or a post-migrate hook that seeds a row."""
    for model in apps.get_app_config("events").get_models():
        assert model.objects.count() == 0, model.__name__
