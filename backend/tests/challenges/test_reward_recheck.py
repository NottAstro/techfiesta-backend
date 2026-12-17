# ruff: noqa: F811  (the fixtures of the condition tests are imported by name)
"""ED-C35 (owner, 17 December): the registration and payment conditions are checked again at reward time. A
condition cancelled or refunded since it was met fails the challenge and no reward issues."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, AccountState
from apps.challenges import worker
from apps.challenges.models import AssignmentState as S
from apps.registrations import cancellation as registration_cancellation
from apps.registrations.models import Registration
from tests.challenges.assignment_world import cid, entries_of, reload
from tests.challenges.test_conditions import (  # noqa: F401  (fixtures)
    accepted,
    at,
    private_media,
    register_free,
    rewards_of,
    run_worker,
    world,
)
from tests.payments.helpers import deliver
from tests.registrations.conftest import _fake_gateway, settled, team_on  # noqa: F401
from tests.registrations.test_confirmation import start
from tests.sidequest.world import signed_in

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-CHL-20", "FR-CHL-24", scope="infrastructure"),
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def cancel_registration(world, who, event) -> None:
    ref = Registration.objects.get(participant=who, event=event).ref
    registration_cancellation.cancel_registration(
        ref, {"reason": "Withdrawn by the organisers."}, actor=world.admin, correlation_id=cid()
    )


def decide(world, row, decision: str = "COMPLETE") -> None:
    from apps.challenges import verification

    verification.verify(
        actor=world.sqm, ref=row.ref, decision=decision, reason="Seen", correlation_id=cid()
    )


def registered_challenge(world, **over):
    event = world.event_row()
    who, row = accepted(world, event, method="STAFF_VERIFIED", **over)
    register_free(who, event)
    run_worker()
    row = reload(row)
    assert row.state == S.COMPLETION_PENDING and row.registration_id
    return event, who, row


def assert_lapsed(row) -> None:
    row = reload(row)
    assert (row.state, row.failure_reason) == (S.FAILED, "CONDITION_WITHDRAWN")
    assert row.closed_at and row.reward_entry_id is None and rewards_of(row) == []


def test_a_registration_cancelled_before_the_reward_fails_the_challenge(world):
    event, who, row = registered_challenge(world)
    cancel_registration(world, who, event)
    decide(world, row)
    assert_lapsed(row)


def test_a_payment_refunded_before_the_reward_fails_the_challenge(world):
    event = world.event_row(paid=True)
    who, row = accepted(world, event, method="STAFF_VERIFIED", paid=True)
    payment, _ = start(signed_in(who).client, [event], 10000)
    assert deliver(payment).status_code == 200
    run_worker()
    assert reload(row).payment_confirmed_at
    assert deliver(payment, event="payment.refunded").status_code == 200
    decide(world, row)
    assert_lapsed(row)


def test_a_blocked_reward_is_rechecked_when_it_is_retried(world):
    event, who, row = registered_challenge(world)
    Account.objects.filter(pk=who.pk).update(state=AccountState.SUSPENDED)
    decide(world, row)
    assert reload(row).state == S.COMPLETED
    cancel_registration(world, who, event)
    Account.objects.filter(pk=who.pk).update(state=AccountState.ACTIVE)
    worker.process_due()
    assert_lapsed(row)
    assert entries_of(row) == []


def test_a_registration_that_still_stands_is_rewarded(world):
    _, _, row = registered_challenge(world)
    decide(world, row)
    assert reload(row).state == S.REWARDED and rewards_of(row) == [("CHALLENGE_REWARD", 8)]
