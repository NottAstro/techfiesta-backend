# ruff: noqa: E501, F811  (long test lines; the registration fixtures are imported by name)
"""4.9c: condition judging, the signal worker, the sweep deferral, verification and the reward
(FR-CHL-19 to 27). Every registration is made through the real checkout or payment path."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from django.db import DatabaseError, connection, transaction

from apps.accounts.models import Account, AccountState, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.challenges import assignment, facts, judge, sweep, verification, worker
from apps.challenges.models import AssignmentState as S
from apps.challenges.models import ChallengeAssignment, ChallengeConditionSignal
from apps.core.errors import ApiError
from apps.events.models import RegisterableEvent
from apps.festival.models import FestivalDay, PlatformSettings
from apps.ledger.models import LedgerEntry
from apps.payments.models import WebhookReceipt
from apps.registrations.models import Registration
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, cid, definition, entries_of, reload, trigger_of
from tests.festival.fest_helpers import make_account
from tests.payments.helpers import deliver
from tests.registrations.conftest import _fake_gateway, settled, team_on  # noqa: F401
from tests.registrations.helpers import checkout, make_event
from tests.registrations.test_confirmation import start
from tests.sidequest.world import signed_in

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs(
        "FR-CHL-19",
        "FR-CHL-20",
        "FR-CHL-21",
        "FR-CHL-24",
        "FR-CHL-26",
        "AT-CHL-10",
        "AT-CHL-12",
        "AT-CHL-13",
        "AT-CHL-14",
        "AT-CHL-15",
        scope="infrastructure",
    ),
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


class Clock:
    """Confirmation and receipt instants are the database's own, so the challenge is drawn and accepted
    "yesterday" (pinned), and everything after runs on the real clock."""

    def __init__(self, monkeypatch) -> None:
        real = clock.instant
        day = clock.ist_date(real()) - timedelta(days=1)
        self.moment = datetime.combine(day, time(10), clock.IST)

        def seed_festival() -> None:
            PlatformSettings.objects.filter(pk=1).update(
                festival_start_date=day, festival_end_date=day + timedelta(days=2)
            )
            for number in (1, 2, 3):
                FestivalDay.objects.get_or_create(day_number=number)

        monkeypatch.setattr("tests.sidequest.world.seed_festival", seed_festival)
        monkeypatch.setattr(clock, "instant", lambda: self.moment or real())

    def release(self) -> None:
        self.moment = None


@pytest.fixture
def at(monkeypatch, db):
    return Clock(monkeypatch)


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


class DrawnWorld(ChallengeWorld):
    def event_row(self, *, paid: bool = False):
        # Registration must already be open at the pinned "yesterday", or nothing is drawn.
        return make_event(fee=10000 if paid else 0, opens_in=timedelta(days=-3))

    def assigned(self, who=None) -> tuple:
        """A trigger is stamped with the database's time, so the worker is run for it by id."""
        who, _ = self.approved(who)
        assignment.process(trigger_of(who).pk)
        return who, ChallengeAssignment.objects.get(participant=who)


@pytest.fixture
def world(at):
    made = DrawnWorld()
    made.clock = at
    return made


def needs(event, *, method="AUTOMATIC", paid=False, **over) -> dict:
    return definition(
        verification_method=method,
        requires_registration=True,
        requires_payment=paid,
        required_event_id=event.pk,
        completion_offset_minutes=over.pop("completion", 2880),
        **over,
    )


def accepted(world, event, **over):
    world.pool(needs(event, **over))
    who, row = world.assigned()
    world.act(who, row, "accept")
    world.clock.release()
    return who, reload(row)


def register_free(who, event) -> None:
    done = checkout(signed_in(who).client, [event], 0)
    assert done.status_code == 201, done.content


def run_worker() -> dict:
    return worker.process_due()


def rewards_of(row):
    return [e for e in entries_of(row) if e[0] == "CHALLENGE_REWARD"]


def test_a_confirmed_registration_completes_an_automatic_challenge_once(world):
    event = world.event_row()
    who, row = accepted(world, event)
    assert row.state == S.COMPLETION_PENDING
    register_free(who, event)
    run_worker()
    row = reload(row)
    assert row.state == S.REWARDED and row.completed_at and row.verified_by_id is None
    assert row.registration_id == Registration.objects.get(participant=who, event=event).pk
    assert rewards_of(row) == [("CHALLENGE_REWARD", 8)]
    done = AuditLog.objects.get(action=AuditAction.CHALLENGE_COMPLETED)
    assert done.metadata["verifier"] == "SYSTEM" and done.metadata["idempotency_key"]
    assert ChallengeConditionSignal.objects.get().state == "PROCESSED"
    worker.evaluate(row.pk)
    run_worker()
    assert rewards_of(row) == [("CHALLENGE_REWARD", 8)]


def test_a_paid_challenge_counts_the_payment_receipt(world):
    event = world.event_row(paid=True)
    who, row = accepted(world, event, paid=True)
    assert row.state == S.PAYMENT_PENDING
    payment, _ = start(signed_in(who).client, [event], 10000)
    assert deliver(payment).status_code == 200
    run_worker()
    row = reload(row)
    assert row.state == S.REWARDED and row.payment_id == payment.pk
    assert row.payment_confirmed_at == row.registration_confirmed_at
    assert AuditLog.objects.filter(action=AuditAction.CHALLENGE_PAYMENT_CONFIRMED).count() == 1


def test_a_registration_made_before_acceptance_is_judged_when_accepting(world):
    event = world.event_row()
    world.pool(needs(event))
    who, row = world.assigned()
    register_free(who, event)
    run_worker()
    assert ChallengeConditionSignal.objects.get().state == "PENDING"  # not accepted yet
    world.act(who, row, "accept")
    assert reload(row).state == S.REWARDED
    run_worker()
    assert ChallengeConditionSignal.objects.get().state == "PROCESSED"


def test_the_sweep_waits_for_an_in_time_fact_and_reconciliation_records_it(world, monkeypatch):
    event = world.event_row()
    who, row = accepted(world, event)
    register_free(who, event)
    lost = {"state": "IGNORED", "processed_at": clock.instant()}
    ChallengeConditionSignal.objects.all().update(**lost)  # a lost signal
    later = row.completion_deadline + timedelta(hours=1)
    monkeypatch.setattr(clock, "instant", lambda: later)
    assert sweep.fail_due() == 0
    row = reload(row)
    assert row.state == S.COMPLETION_PENDING and row.sweep_deferred_at == later
    assert run_worker()["reconciled"] == 1
    assert reload(row).state == S.REWARDED


def test_a_confirmation_after_the_deadline_never_counts(world):
    event = world.event_row()
    who, row = accepted(world, event, completion=60)  # the deadline was yesterday
    register_free(who, event)
    run_worker()
    assert (reload(row).state, reload(row).registration_id) == (S.COMPLETION_PENDING, None)
    assert sweep.fail_due() == 1
    run_worker()
    assert reload(row).state == S.FAILED and rewards_of(row) == []


def test_at_chl_12_a_webhook_after_the_deadline_fails_the_challenge(world):
    event = world.event_row(paid=True)
    who, row = accepted(world, event, paid=True, completion=60)  # the deadline was yesterday
    payment, _ = start(signed_in(who).client, [event], 10000)
    assert deliver(payment).status_code == 200
    run_worker()
    assert (reload(row).state, reload(row).payment_id) == (S.PAYMENT_PENDING, None)
    assert sweep.fail_due() == 1
    run_worker()
    assert reload(row).state == S.FAILED and rewards_of(row) == []


def test_a_suspended_participant_is_rewarded_after_reinstatement(world):
    event = world.event_row()
    who, row = accepted(world, event)
    register_free(who, event)
    Account.objects.filter(pk=who.pk).update(state=AccountState.SUSPENDED)
    run_worker()
    row = reload(row)
    assert (row.state, row.reward_blocked_reason) == (S.COMPLETED, "ACCOUNT_NOT_ACTIVE")
    worker.evaluate(row.pk)
    assert AuditLog.objects.filter(action=AuditAction.CHALLENGE_REWARD_BLOCKED).count() == 1
    Account.objects.filter(pk=who.pk).update(state=AccountState.ACTIVE)
    assert run_worker()["retried"] == 1
    row = reload(row)
    assert (row.state, row.reward_blocked_reason) == (S.REWARDED, "")
    assert rewards_of(row) == [("CHALLENGE_REWARD", 8)]


def decide(actor, row, decision="COMPLETE", reason="Seen at the stall"):
    return verification.verify(
        actor=actor, ref=row.ref, decision=decision, reason=reason, correlation_id=cid()
    )


def refused(actor, row, *, status, **over) -> ApiError:
    with pytest.raises(ApiError) as caught:
        decide(actor, row, **over)
    assert caught.value.status == status, caught.value
    return caught.value


def staff_accepted(world, **over):
    world.pool(definition(completion_offset_minutes=2880, **over))
    who, row = world.assigned()
    world.act(who, row, "accept")
    return who, reload(row)


def test_a_staff_verifier_completes_and_rewards_once(world):
    _, row = staff_accepted(world)
    decide(world.sqm, row)
    row = reload(row)
    assert row.state == S.REWARDED and row.verified_by_id == world.sqm.pk
    assert row.verification_reason == "Seen at the stall" and rewards_of(row) == [("CHALLENGE_REWARD", 8)]
    done = AuditLog.objects.get(action=AuditAction.CHALLENGE_VERIFIED)
    assert done.reason == "Seen at the stall" and done.actor_id == world.sqm.pk
    # AT-CHL-15: the FR-CHL-25 fields, joined from the entry, the assignment and the audit row
    entry = LedgerEntry.objects.get(pk=row.reward_entry_id)
    assert entry.participant_id == row.participant_id and entry.source_id == str(row.pk)
    assert (
        entry.ref and entry.idempotency_key and entry.created_at and row.completed_at
    )  # the SRS verified_at
    assert row.definition_id and row.definition_version and row.pool_version_id and row.ref
    assert refused(world.admin, row, status=409).code == "CHALLENGE_ALREADY_RESOLVED"
    assert rewards_of(row) == [("CHALLENGE_REWARD", 8)]


def test_a_failed_review_keeps_the_fee_and_pays_nothing(world):
    _, row = staff_accepted(world)
    decide(world.admin, row, "FAIL", "Not done")
    row = reload(row)
    assert (row.state, row.failure_reason) == (S.FAILED, "REVIEW_FAILED") and rewards_of(row) == []


def test_verification_refusals(world):
    event = world.event_row()
    _, row = staff_accepted(world, requires_registration=True, required_event_id=event.pk)
    assert refused(world.sqm, row, status=409).extra["reason"] == "CONDITIONS_UNMET"
    refused(world.sqm, row, status=400, reason=" ")
    refused(world.sqm, row, status=400, decision="MAYBE")
    for role in (Role.COIN_MANAGER, Role.VOLUNTEER):
        refused(make_account(role), row, status=403)
    refused(make_account(Role.EVENT_COORDINATOR), row, status=404)  # no grant: told nothing
    assert reload(row).state == S.COMPLETION_PENDING


def test_completion_after_the_deadline_is_refused(world, monkeypatch):
    _, row = staff_accepted(world)
    monkeypatch.setattr(clock, "instant", lambda: row.completion_deadline)
    assert refused(world.sqm, row, status=409).code == "CHALLENGE_DEADLINE_PASSED"


def test_the_database_ties_the_reward_entry_to_its_assignment(world):
    _, first = staff_accepted(world)
    decide(world.sqm, first)
    second_who, second = world.assigned()
    world.act(second_who, second, "accept")
    ChallengeAssignment.objects.filter(pk=second.pk).update(state=S.COMPLETED, completed_at=clock.instant())
    # any other entry than this assignment's own reward is refused when the transaction commits
    fee_or_quest = LedgerEntry.objects.exclude(pk=reload(first).reward_entry_id)
    other = fee_or_quest.values_list("pk", flat=True).first()
    with pytest.raises(DatabaseError, match="challenge reward"), transaction.atomic():
        ChallengeAssignment.objects.filter(pk=second.pk).update(state=S.REWARDED, reward_entry_id=other)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS challenges_assignment_reward_link IMMEDIATE")


def test_c10_a_fault_in_the_confirm_hook_leaves_the_payment_and_the_next_pass_recovers(world, monkeypatch):
    event = world.event_row(paid=True)
    who, row = accepted(world, event, paid=True)
    payment, _ = start(signed_in(who).client, [event], 10000)

    def broken(*args, **kwargs):
        raise DatabaseError("synthetic fault in the signal insert")

    monkeypatch.setattr(ChallengeConditionSignal.objects, "bulk_create", broken)
    assert deliver(payment).status_code == 200
    assert Registration.objects.get(participant=who, event=event).state == "CONFIRMED"
    assert not ChallengeConditionSignal.objects.exists()
    assert run_worker()["reconciled"] == 1
    assert reload(row).state == S.REWARDED


def test_an_unprocessed_capture_received_in_time_holds_the_deadline(world, monkeypatch):
    event = world.event_row(paid=True)
    who, row = accepted(world, event, paid=True)
    payment, _ = start(signed_in(who).client, [event], 10000)
    monkeypatch.setattr(clock, "instant", lambda: row.completion_deadline + timedelta(hours=1))
    held = WebhookReceipt.objects.create(
        provider="fake",
        event_key="synthetic-waiting-capture",
        payment=payment,
        source="WEBHOOK",
        event_kind="CAPTURED",
        outcome="RECEIVED",
        raw_body=b"{}",
        body_sha256="0" * 64,
        body_bytes=2,
        signature="synthetic",
    )
    assert held.pk and sweep.fail_due() == 0
    assert reload(row).state == S.PAYMENT_PENDING and reload(row).sweep_deferred_at


@pytest.mark.parametrize("change", ["live", "cancelled", "closed"])
def test_no_fee_is_taken_once_the_event_cannot_be_joined(world, change):
    event = world.event_row()
    world.pool(needs(event, is_free=False, acceptance_fee=5))
    who, row = world.assigned()
    updates = {
        "live": {"state": "LIVE"},
        "cancelled": {
            "cancelled_at": clock.instant(),
            "cancelled_by": Account.objects.filter(role=Role.ADMIN).first(),
            "cancel_reason": "Synthetic",
        },
        "closed": {"state": "REGISTRATION_CLOSED"},
    }[change]
    RegisterableEvent.objects.filter(pk=event.pk).update(**updates)
    refusal = world.act(who, row, "accept", status=409)
    assert refusal["reason"] == "NO_LONGER_COMPLETABLE"
    assert reload(row).state == S.ASSIGNED and entries_of(row) == []


def test_only_the_participants_own_facts_inside_the_window_count(world):
    """CL-19 and CL-21: nothing from before the assignment, and only the participant's own payment."""
    event = world.event_row(paid=True)
    who, row = accepted(world, event, paid=True)
    payment, _ = start(signed_in(who).client, [event], 10000)
    assert deliver(payment).status_code == 200
    row = reload(row)
    registration = Registration.objects.get(participant=who, event=event).pk
    assert set(judge.new_facts(row)) >= {"registration_id", "payment_id"}
    assert facts.payment_fact(registration_id=registration, participant_id=world.sqm.pk) is None
    row.assigned_at = row.completion_deadline  # in memory: the facts now predate the assignment
    assert judge.new_facts(row) == {}
