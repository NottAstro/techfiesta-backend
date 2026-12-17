# ruff: noqa: S101
"""An Admin edits a tier: the audit holds who, when and both values, and an attempt that already exists keeps
the reward and thresholds it was made under (FR-CFG-15, FR-SQ-25)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.ledger.models import LedgerEntry
from apps.sidequest.models import AttemptState, DifficultyTier
from tests.sidequest.test_review_and_rewards import _submitted
from tests.sidequest.world import LAB, call, signed_in

pytestmark = pytest.mark.django_db

ADMIN = "/api/admin/sidequest"


def _edit(world, **changes):
    tier = DifficultyTier.objects.get(activity=world.activity, code="EASY")
    response = call(
        signed_in(world.admin), "PATCH", f"{ADMIN}/tiers/{tier.pk}", {"version": tier.version, **changes}
    )
    assert response.status_code == 200, response.content
    return response.json()["tier"]


def _approve(world, attempt):
    return call(
        signed_in(world.sqm),
        "POST",
        f"{LAB}/attempts/{attempt.ref}/review",
        {"decision": "APPROVE", "notes": "Clean", "version": attempt.version},
    )


@pytest.mark.srs("FR-CFG-15", "FR-SQ-25")
def test_an_edit_keeps_the_tier_and_is_audited_with_both_values(world):
    before = DifficultyTier.objects.get(activity=world.activity, code="EASY")
    after = _edit(world, reward_coins=40, label="Starter")

    assert (after["id"], after["reward_coins"], after["label"]) == (before.pk, 40, "Starter")
    row = AuditLog.objects.filter(action=AuditAction.SIDEQUEST_TIER_SAVED).latest("pk")
    assert row.actor_id == world.admin.pk and row.created_at is not None
    assert row.metadata["before"] == {"reward_coins": before.reward_coins, "label": before.label}
    assert row.metadata["after"] == {"reward_coins": 40, "label": "Starter"}


@pytest.mark.srs("FR-CFG-15")
def test_a_waiting_attempt_is_paid_what_it_was_made_under_and_a_new_one_the_new_reward(world):
    _, waiting = _submitted(world)
    _edit(world, reward_coins=500)

    shown = signed_in(world.sqm).get(f"{LAB}/attempts/{waiting.ref}").json()
    assert shown["attempt"]["tier"]["reward_coins"] == 10
    paid = _approve(world, waiting)
    assert paid.status_code == 200, paid.content
    assert LedgerEntry.objects.get(ref=paid.json()["attempt"]["reward_entry_ref"]).amount == 10

    _, later = _submitted(world)
    paid_later = _approve(world, later)
    assert LedgerEntry.objects.get(ref=paid_later.json()["attempt"]["reward_entry_ref"]).amount == 500
    assert LedgerEntry.objects.get(ref=paid.json()["attempt"]["reward_entry_ref"]).amount == 10


@pytest.mark.srs("FR-CFG-15", "FR-SQ-51d")
def test_a_raised_threshold_does_not_fail_an_attempt_already_made(world):
    _edit(world, min_accuracy=90)
    _, waiting = _submitted(world, accuracy=95)
    _edit(world, min_accuracy=99)

    response = _approve(world, waiting)

    assert response.status_code == 200, response.content
    assert response.json()["attempt"]["state"] == AttemptState.REWARDED
    assert DifficultyTier.objects.get(activity=world.activity, code="EASY").min_accuracy == Decimal("99")
