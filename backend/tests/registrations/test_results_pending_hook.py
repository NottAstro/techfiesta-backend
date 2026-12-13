# ruff: noqa: E501  (long lines in test data)
"""Held rows at the end of an event (slice 4.6d1 CP-3; plan 4.6d RL-23, B-3, section 5.8; 4.6c review M-4;
FR-CFG-17, FR-REG-42). Nothing calls `transition_hooks.run` yet (4.6f builds the edges), so the registered hook and
the registered providers are proven directly, as the 4.10 hook is."""

from __future__ import annotations

import pytest
from django.db import connection, transaction

from apps.audit.models import AuditLog
from apps.events import blockers, transition_hooks
from apps.events.models import RegisterableEvent
from apps.ledger import verify as ledger_verify
from apps.registrations import hooks, verify
from apps.registrations.models import Registration
from tests.registrations.cancel_world import held, ledger_sources, paid, rewarded_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.fixture(autouse=True)
def _sources():
    ledger_sources()


def _event() -> RegisterableEvent:
    return RegisterableEvent.objects.get(pk=rewarded_event(capacity=4).pk)


def test_the_hook_and_both_providers_are_registered_from_ready():
    assert hooks.void_held_at_end in transition_hooks.registered("RESULTS_PENDING")
    assert hooks.held_rows_with_rewards in blockers._PROVIDERS["RESULTS_PENDING"]
    assert hooks.pending_team_confirmations in blockers._PROVIDERS["ADMIN_FINALIZED"]


@pytest.mark.srs("FR-CFG-17", "FR-REG-42", scope="infrastructure")
def test_the_hook_voids_every_held_row_event_ended_as_system_and_returns_each_place_once():
    event = _event()
    row_a, row_b = held(event), held(event)
    confirmed = paid(event)
    event.refresh_from_db()
    taken = event.places_taken
    with transaction.atomic():
        transition_hooks.run(event, "RESULTS_PENDING")
    for row in (row_a, row_b):
        stored = Registration.objects.get(pk=row.pk)
        assert (stored.state, stored.void_reason) == ("VOID", "EVENT_ENDED") and stored.voided_at is not None
    assert Registration.objects.get(pk=confirmed.pk).state == "CONFIRMED"  # only held rows end
    event.refresh_from_db()
    assert event.places_taken == taken - 2
    rows = AuditLog.objects.filter(action="registration.voided", metadata__void_reason="EVENT_ENDED")
    assert (
        rows.count() == 2
        and {r.actor_role for r in rows} == {"SYSTEM"}
        and all(r.actor_id is None for r in rows)
    )
    assert verify.problems() == [] and ledger_verify.problems(strict_corrections=True) == []


def test_a_row_that_left_the_held_state_under_the_locks_stops_the_hook(monkeypatch):
    """Review F4: the VOID update filters on the state and must change exactly one row."""
    event = _event()
    row = held(event)
    real = Registration.objects.filter

    class Racy:
        def __init__(self, qs):
            self.qs = qs

        def update(self, **kwargs):
            return 0 if kwargs.get("void_reason") == "EVENT_ENDED" else self.qs.update(**kwargs)

    def spy(*args, **kwargs):
        qs = real(*args, **kwargs)
        return Racy(qs) if kwargs.get("state") == "PENDING_TEAM_CONFIRMATION" and "pk" in kwargs else qs

    monkeypatch.setattr(Registration.objects, "filter", spy)
    with pytest.raises(RuntimeError, match="changed under its order lock"), transaction.atomic():
        hooks.void_held_at_end(event)
    monkeypatch.undo()
    assert Registration.objects.get(pk=row.pk).state == "PENDING_TEAM_CONFIRMATION"


def test_a_second_run_changes_nothing():
    event = _event()
    held(event)
    with transaction.atomic():
        hooks.void_held_at_end(event)
    audits = AuditLog.objects.count()
    with transaction.atomic():
        hooks.void_held_at_end(event)
    assert AuditLog.objects.count() == audits


def test_a_held_row_that_carries_a_reward_is_listed_and_the_hook_raises_without_voiding_anything():
    event = _event()
    clean = held(event)
    rewarded = held(event)
    # plant the unreversed reward 4.6c1b's demotion can leave behind (B-7): a PENDING row with coins. Today's
    # `confirm_shape` CHECK forbids it, so the CHECK is dropped inside this rolled-back test transaction.
    from tests.registrations.helpers import planted

    planted(
        [
            (
                "ALTER TABLE registrations_registration DROP CONSTRAINT registrations_registration_confirm_shape",
                [],
            ),
            ("UPDATE registrations_registration SET base_coins_awarded = 50 WHERE id = %s", [rewarded.pk]),
        ]
    )
    listed = hooks.held_rows_with_rewards(event)
    assert [(b.kind, b.count, b.refs) for b in listed] == [
        ("registrations.held_rows_with_rewards", 1, (rewarded.ref,))
    ]
    with pytest.raises(RuntimeError, match="unreversed reward"), transaction.atomic():
        hooks.void_held_at_end(event)
    assert Registration.objects.get(pk=clean.pk).state == "PENDING_TEAM_CONFIRMATION"


def test_the_finalisation_provider_lists_pending_rows_bounded_to_fifty_refs():
    event = _event()
    assert hooks.pending_team_confirmations(event) == []
    a, b = held(event), held(event)
    listed = hooks.pending_team_confirmations(event)
    assert len(listed) == 1 and listed[0].count == 2 and set(listed[0].refs) == {a.ref, b.ref}
    assert listed[0].kind == "registrations.pending_confirmations"
    # the same list through the FR-CFG-17 registry the transition and the blockers route use
    found = blockers.blockers_for(event, "ADMIN_FINALIZED")
    assert [x.kind for x in found] == ["registrations.pending_confirmations"]
    assert blockers.blockers_for(event, "RESULTS_PENDING") == []


def test_a_busy_participant_fails_the_hook_closed():
    """A participant row held by another transaction cannot be skipped over: the hook raises 409 and voids nothing."""
    from apps.core.errors import ApiError, ErrorCode
    from apps.registrations import locks

    event = _event()
    row = held(event)
    original = locks._lock_one
    locks._lock_one = lambda table, pk, mode, *, skip_locked: False
    try:
        with pytest.raises(ApiError) as refused, transaction.atomic():
            hooks.void_held_at_end(event)
        assert refused.value.status == 409
        assert refused.value.code == ErrorCode.VALIDATION_FAILED
        assert "busy" in refused.value.message
    finally:
        locks._lock_one = original
    assert Registration.objects.get(pk=row.pk).state == "PENDING_TEAM_CONFIRMATION"
    assert connection.in_atomic_block
