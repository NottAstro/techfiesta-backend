# ruff: noqa: S101
"""Regressions for the independent review of 9a9f3cd (M-1, M-2, L-2, L-3, L-4, L-6)."""

from __future__ import annotations

import psycopg
import pytest
from django.db import DatabaseError, OperationalError, transaction

from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.challenges import assignment, conditions, sweep
from apps.challenges.models import ChallengeAssignment, ChallengeTrigger
from apps.events.models import RegisterableEvent
from apps.festival.models import PlatformSettings
from apps.registrations import capacity
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, definition, reload, trigger_of
from tests.sidequest.world import call, ist, signed_in

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def at(monkeypatch):
    state = {"moment": ist(1, 10, 0)}
    monkeypatch.setattr(clock, "instant", lambda: state["moment"])

    def move(day: int = 1, hour: int = 10, minute: int = 0):
        state["moment"] = ist(day, hour, minute)

    return move


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


@pytest.fixture
def world(db):
    return ChallengeWorld()


def needing(event) -> dict:
    return definition(requires_registration=True, required_event_id=event.pk, verification_method="AUTOMATIC")


# --- M-1: never assign what cannot be completed (FR-CHL-11e, B-38) ------------------------------------------

BLOCKERS = {
    "ineligible": {"eligible_years": ["5"]},
    "closed": {"state": "REGISTRATION_CLOSED"},
    "closes_before_acceptance": {"registration_closes_at": ist(1, 10, 15)},
    "not_yet_open": {"registration_opens_at": ist(1, 11, 0)},
}


@pytest.mark.srs("FR-CHL-12", "FR-CHL-11e", scope="infrastructure")
@pytest.mark.parametrize("why", list(BLOCKERS))
def test_an_event_that_cannot_be_registered_for_in_time_is_not_drawn(world, why):
    event = world.event_row()
    RegisterableEvent.objects.filter(pk=event.pk).update(**BLOCKERS[why])
    world.pool(needing(event))
    who, _ = world.approved()
    assignment.process_due()
    assert not ChallengeAssignment.objects.exists()
    assert trigger_of(who).skip_reason == "NO_ELIGIBLE_CHALLENGE"


@pytest.mark.srs("FR-CHL-12", scope="infrastructure")
def test_a_full_event_is_not_drawn_and_an_open_one_is(world, monkeypatch):
    full, open_ = world.event_row(), world.event_row()
    RegisterableEvent.objects.filter(pk=full.pk).update(capacity_limit=1)
    monkeypatch.setattr(capacity, "live_count", lambda event_id, instant: 1 if event_id == full.pk else 0)
    world.pool(needing(full), needing(open_))
    _, row = world.assigned()
    assert row.terms_snapshot["required_event_id"] == open_.pk
    assert row.candidate_ids == [row.definition_id]


# --- L-2: the database keeps the acceptance facts -----------------------------------------------------------


def refused(row, **change) -> None:
    with pytest.raises(DatabaseError), transaction.atomic():
        ChallengeAssignment.objects.filter(pk=row.pk).update(**change)


@pytest.mark.srs("FR-CHL-8", "FR-CHL-10", scope="infrastructure")
def test_the_database_keeps_acceptance_fee_and_withdrawal_consistent(world):
    world.pool(definition(is_free=False, acceptance_fee=5))
    who, row = world.assigned()
    refused(row, accepted_at=ist(1, 10, 1))  # accepted, still ASSIGNED
    refused(row, rejected_after_accept=True)
    refused(row, state="COMPLETION_PENDING")  # accepted state without an acceptance
    refused(row, state="COMPLETION_PENDING", accepted_at=ist(1, 10, 1))  # a fee challenge without its entry
    refused(row, state="REJECTED", rejected_after_accept=True)
    world.act(who, row, "accept")
    refused(row, acceptance_fee_entry=None)
    refused(row, accepted_at=None)
    refused(row, state="REJECTED")  # a withdrawal is marked as one
    world.act(who, row, "reject")
    refused(row, rejected_after_accept=False)


@pytest.mark.srs("FR-CHL-7e", scope="infrastructure")
def test_a_fee_entry_cannot_be_attached_after_a_free_acceptance(world):
    world.pool()
    who, row = world.assigned()
    world.act(who, row, "accept")
    from apps.ledger.models import LedgerEntry

    refused(row, acceptance_fee_entry=LedgerEntry.objects.order_by("pk").first())


# --- L-3: a trigger that keeps failing is given up ----------------------------------------------------------


@pytest.mark.srs("FR-CHL-11", scope="infrastructure")
def test_a_trigger_that_keeps_failing_is_skipped_after_the_limit(world, monkeypatch):
    world.pool()
    who, _ = world.approved()

    def broken(*args, **kwargs):
        raise RuntimeError("injected")

    monkeypatch.setattr(assignment, "_assign", broken)
    for _ in range(assignment.MAX_ERRORS):
        ChallengeTrigger.objects.filter(state="PENDING").update(next_try_at=ist(1, 9, 0))
        assignment.process_due()
    trigger = trigger_of(who)
    assert (trigger.state, trigger.skip_reason, trigger.errors) == ("SKIPPED", "ERROR_LIMIT", 10)
    assert AuditLog.objects.filter(action=AuditAction.CHALLENGE_ASSIGNMENT_SKIPPED).count() == 1


# --- L-4: deferred rows do not starve the fail sweep --------------------------------------------------------


@pytest.mark.srs("FR-CHL-23", scope="infrastructure")
def test_a_deferred_row_does_not_keep_the_others_from_failing(world, at, monkeypatch):
    world.pool()
    first_who, first = world.assigned()
    second_who, second = world.assigned()
    world.act(first_who, first, "accept")
    at(1, 10, 1)
    world.act(second_who, second, "accept")
    monkeypatch.setattr(sweep, "BATCH", 1)
    monkeypatch.setattr(conditions, "_DEFERRALS", [lambda row: row.pk == first.pk])
    at(1, 12, 5)
    assert sweep.fail_due() == 0
    assert sweep.fail_due() == 1
    assert (reload(first).state, reload(second).state) == ("COMPLETION_PENDING", "FAILED")


# --- L-6: the allowance bound -------------------------------------------------------------------------------


@pytest.mark.srs("FR-CHL-14", scope="infrastructure")
def test_the_daily_allowance_is_bounded_to_ten(world):
    admin = signed_in(world.admin)
    version = call(admin, "GET", "/api/admin/config").json()["version"]
    body = {"version": version, "reason": "Test", "challenge_daily_allowance": 11}
    assert call(admin, "PATCH", "/api/admin/config", body).status_code == 400
    body["challenge_daily_allowance"] = 10
    assert call(admin, "PATCH", "/api/admin/config", body).status_code == 200
    assert PlatformSettings.objects.get(pk=1).challenge_daily_allowance == 10


# --- N-1: the required event is open until the acceptance deadline ------------------------------------------


@pytest.mark.srs("FR-CHL-12", scope="infrastructure")
def test_an_event_closing_after_the_acceptance_deadline_is_drawn(world):
    event = world.event_row()
    RegisterableEvent.objects.filter(pk=event.pk).update(registration_closes_at=ist(1, 11, 0))
    world.pool(needing(event))
    _, row = world.assigned()
    assert row.terms_snapshot["required_event_id"] == event.pk


# --- N-2: a failing trigger never stops the batch -----------------------------------------------------------


def _broken_for(monkeypatch, who, error: Exception) -> None:
    real = assignment._assign

    def assign(trigger, account):
        if account.pk == who.pk:
            raise error
        return real(trigger, account)

    monkeypatch.setattr(assignment, "_assign", assign)


@pytest.mark.srs("FR-CHL-11", scope="infrastructure")
def test_a_skip_that_fails_neither_stops_the_batch_nor_keeps_the_row_first(world, monkeypatch):
    world.pool()
    bad, _ = world.approved()
    good, _ = world.approved()
    ChallengeTrigger.objects.filter(participant=bad).update(errors=assignment.MAX_ERRORS - 1)
    _broken_for(monkeypatch, bad, RuntimeError("injected"))

    def no_skip(*args, **kwargs):
        raise RuntimeError("injected")

    monkeypatch.setattr(assignment, "_skip", no_skip)
    assignment.process_due()
    stuck = trigger_of(bad)
    assert stuck.state == "PENDING" and stuck.next_try_at > ist(1, 10, 0)
    assert ChallengeAssignment.objects.filter(participant=good).exists()


@pytest.mark.srs("FR-CHL-11", scope="infrastructure")
def test_a_lock_timeout_is_retried_without_counting_toward_the_limit(world, monkeypatch):
    world.pool()
    who, _ = world.approved()
    busy = OperationalError("canceling statement due to lock timeout")
    busy.__cause__ = psycopg.errors.LockNotAvailable()
    _broken_for(monkeypatch, who, busy)
    assignment.process_due()
    trigger = trigger_of(who)
    assert (trigger.state, trigger.errors) == ("PENDING", 0)
    assert trigger.next_try_at > ist(1, 10, 0)
