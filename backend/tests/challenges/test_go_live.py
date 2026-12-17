"""ED-C32 (owner, 17 December): no challenge for an approval made before the feature went live."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.challenges import assignment
from apps.challenges.models import ChallengeTrigger
from apps.festival import service as settings_service
from apps.festival.models import PlatformSettings
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, cid, go_live
from tests.sidequest.world import ist

NOW = ist(1, 10, 0)

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-CHL-11a", scope="infrastructure")]


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: NOW)


@pytest.fixture
def world(db):
    made = ChallengeWorld()
    made.pool()
    return made


def triggers(who) -> int:
    return ChallengeTrigger.objects.filter(participant=who).count()


def test_with_the_marker_unset_nothing_is_issued(world):
    go_live(None)
    who, _ = world.approved()
    assert triggers(who) == 0
    assert assignment.reconcile() == 0 and triggers(who) == 0


def test_setting_the_marker_backfills_nothing_approved_before_it(world):
    go_live(None)
    who, _ = world.approved()
    go_live(NOW + timedelta(seconds=1))
    assert assignment.reconcile() == 0 and triggers(who) == 0


def test_an_approval_after_the_marker_is_issued_and_still_reconciled(world, monkeypatch):
    who, _ = world.approved()
    assert triggers(who) == 1
    monkeypatch.setattr(assignment, "_insert_trigger", lambda *args: None)  # a lost hook
    lost, _ = world.approved()
    assert triggers(lost) == 0
    monkeypatch.undo()
    monkeypatch.setattr(clock, "instant", lambda: NOW)
    assert assignment.reconcile() == 1 and triggers(lost) == 1


def test_a_future_marker_issues_nothing_until_then(world):
    go_live(NOW + timedelta(days=1))
    who, _ = world.approved()
    assert assignment.reconcile() == 0 and triggers(who) == 0


def _change(world, value):
    version = PlatformSettings.objects.get(pk=1).version
    return settings_service.update_settings(
        {"challenges_live_since": value},
        expected_version=version,
        actor=world.admin,
        reason="Go live",
        correlation_id=cid(),
    )


def test_an_admin_cannot_backdate_the_marker(world):
    go_live(None)
    with pytest.raises(settings_service.SettingsValidationError) as refused:
        _change(world, (timezone.now() - timedelta(days=1)).isoformat())
    assert "challenges_live_since" in refused.value.errors
    assert PlatformSettings.objects.get(pk=1).challenges_live_since is None
    assert _change(world, timezone.now().isoformat()).challenges_live_since is not None
    assert _change(world, None).challenges_live_since is None
