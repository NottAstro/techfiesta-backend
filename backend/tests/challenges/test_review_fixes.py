# ruff: noqa: F811  (fixtures imported by name)
"""4.9c review findings: no fee for a payment that can never count (M-2), a bounded wait for an unprocessed
capture (M-3), when a review may fail (L-1), and the runtime role's DELETE on the 4.9b tables."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from apps.accounts.models import Role
from apps.challenges import monitor, sweep
from apps.challenges.models import AssignmentState as S
from apps.challenges.models import ChallengeAssignment, ChallengeTrigger
from apps.payments import reconcile
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment, WebhookReceipt
from apps.registrations.models import Registration
from apps.sidequest import clock
from tests.challenges.assignment_world import entries_of, reload
from tests.challenges.test_conditions import (  # noqa: F401
    accepted,
    at,
    decide,
    needs,
    private_media,
    refused,
    run_worker,
    staff_accepted,
    world,
)
from tests.festival.fest_helpers import make_account
from tests.ledger.helpers import sqlstate
from tests.payments.helpers import deliver
from tests.registrations.conftest import _fake_gateway, settled, team_on  # noqa: F401
from tests.registrations.team_world import client_for, make_team, person, send, slot_of, team_event
from tests.registrations.test_confirmation import start
from tests.sidequest.world import signed_in

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-CHL-20", "FR-CHL-23", "FR-CHL-24", scope="infrastructure"),
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]
RESTRICT_VIOLATION = "23001"


def paid_team_member(world, *, accept_first: bool):
    """The participant joins a team whose leader is the payer. Returns (who, assignment, event, leader)."""
    event = team_event(opens_in=timedelta(days=-3))
    world.pool(needs(event, paid=True))
    who, row = world.assigned()
    if accept_first:
        world.act(who, row, "accept")
    leader = person()
    team, _ = make_team(leader, event, [who.sap_id or who.unique_user_id])
    joined = send(client_for(who), "POST", f"/api/invitations/{slot_of(team, who).ref}/accept", {})
    assert joined.status_code == 200, joined.content
    return who, reload(row), event, leader


def pay_by_reconciliation(admin, payment) -> None:
    """The webhook never came; an Admin applies the capture (CL-17)."""
    sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id="pay_reconciled")
    result = reconcile.apply_missed(
        payment_ref=payment.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="Webhook missed"
    )
    assert result.outcome == "APPLIED"


def assert_refused_without_fee(world, who, row):
    body = world.act(who, row, "accept", status=409)
    assert body["reason"] == "NO_LONGER_COMPLETABLE"
    assert reload(row).state == S.ASSIGNED and entries_of(row) == []


def test_a_team_member_who_cannot_be_the_payer_is_not_charged(world):
    who, row, _, _ = paid_team_member(world, accept_first=False)
    assert_refused_without_fee(world, who, row)


def test_a_payment_no_webhook_confirmed_is_not_charged_for(world):
    event = world.event_row(paid=True)
    world.pool(needs(event, paid=True, is_free=False, acceptance_fee=5))
    who, row = world.assigned()
    payment, _ = start(signed_in(who).client, [event], 10000)
    pay_by_reconciliation(world.admin, payment)
    assert_refused_without_fee(world, who, row)


def test_the_payer_of_an_unpaid_order_may_still_accept(world):
    event = world.event_row(paid=True)
    world.pool(needs(event, paid=True))
    who, row = world.assigned()
    start(signed_in(who).client, [event], 10000)
    world.act(who, row, "accept")
    assert reload(row).state == S.PAYMENT_PENDING


def test_cl17_a_reconciliation_receipt_never_meets_the_payment_condition(world):
    event = world.event_row(paid=True)
    who, row = accepted(world, event, paid=True)
    payment, _ = start(signed_in(who).client, [event], 10000)
    pay_by_reconciliation(world.admin, payment)
    run_worker()
    row = reload(row)
    assert (row.state, row.payment_id) == (S.PAYMENT_PENDING, None)
    assert row.registration_id is not None


def test_cl21_a_member_whose_leader_paid_does_not_meet_the_payment_condition(world):
    who, row, _, leader = paid_team_member(world, accept_first=True)
    world.clock.release()
    order = Registration.objects.get(participant=who, team__isnull=False).order
    started = send(
        client_for(leader),
        "POST",
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order.ref},
        key=f"pay-{uuid.uuid4().hex}",
    )
    assert started.status_code == 201, started.content
    assert deliver(Payment.objects.get(ref=started.json()["payment"]["id"])).status_code == 200
    run_worker()
    row = reload(row)
    assert (row.state, row.payment_id) == (S.PAYMENT_PENDING, None)


def waiting_capture(payment):
    return WebhookReceipt.objects.create(
        provider="fake",
        event_key=f"synthetic-{uuid.uuid4().hex}",
        payment=payment,
        source="WEBHOOK",
        event_kind="CAPTURED",
        outcome="RECEIVED",
        raw_body=b"{}",
        body_sha256="0" * 64,
        body_bytes=2,
        signature="synthetic",
    )


def at_time(monkeypatch, moment):
    monkeypatch.setattr(clock, "instant", lambda: moment)


def test_the_wait_for_an_unprocessed_capture_ends_after_a_day(world, monkeypatch):
    event = world.event_row(paid=True)
    who, row = accepted(world, event, paid=True)
    payment, _ = start(signed_in(who).client, [event], 10000)
    waiting_capture(payment)
    limit = row.completion_deadline + sweep.RECEIPT_COMMIT_MARGIN + timedelta(hours=24)
    at_time(monkeypatch, limit - timedelta(seconds=1))
    assert sweep.fail_due() == 0
    at_time(monkeypatch, limit)
    assert sweep.fail_due() == 1
    assert reload(row).state == S.FAILED


def test_a_registration_only_challenge_does_not_wait_for_a_capture(world, monkeypatch):
    event = world.event_row(paid=True)
    who, row = accepted(world, event)
    payment, _ = start(signed_in(who).client, [event], 10000)
    waiting_capture(payment)
    at_time(monkeypatch, row.completion_deadline + timedelta(hours=1))
    assert sweep.fail_due() == 1


def test_an_evidence_challenge_is_failed_only_after_a_submission(world):
    _, row = staff_accepted(world, verification_method="EVIDENCE_REVIEWED", requires_evidence=True)
    assert refused(world.sqm, row, status=409, decision="FAIL").extra["reason"] == "CONDITIONS_UNMET"
    assert reload(row).state == S.COMPLETION_PENDING
    assert monitor.detail(world.sqm, reload(row), clock.instant())["can_review"] is False


def test_an_out_of_scope_coordinator_is_told_nothing(world):
    _, row = staff_accepted(world)
    assert refused(make_account(Role.EVENT_COORDINATOR), row, status=404)


def test_the_runtime_role_cannot_delete_a_trigger_or_an_assignment(world, as_runtime_role):
    _, row = staff_accepted(world)
    trigger = ChallengeTrigger.objects.get(pk=ChallengeAssignment.objects.get(pk=row.pk).trigger_id)
    for table, pk in (
        ("challenges_challengeassignment", row.pk),
        ("challenges_challengetrigger", trigger.pk),
    ):
        with as_runtime_role():
            assert sqlstate(f"DELETE FROM {table} WHERE id = %s", [pk]) == RESTRICT_VIOLATION  # noqa: S608
    assert reload(row)
