# ruff: noqa: S101, E501
"""4.9b: accept, reject and withdraw, the fee, the deadline sweep, the reminder and who may do what
(FR-CHL-8 to 10, 16 to 18, 23, 27; AT-CHL-05 to 09, 11, 17; ED-13)."""

from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.db import DatabaseError, transaction

from apps.accounts.models import Account, AccountState, Role
from apps.audit.models import AuditLog
from apps.challenges import conditions, sweep
from apps.challenges.models import ChallengeAssignment
from apps.festival.models import PlatformSettings
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.notifications import templates
from apps.notifications.models import EmailLog
from apps.sidequest import clock
from tests.challenges.assignment_world import (
    ChallengeWorld,
    definition,
    entries_of,
    reload,
)
from tests.sidequest.world import call, ist, person, signed_in

pytestmark = pytest.mark.django_db

FEE = {"is_free": False, "acceptance_fee": 5}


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


def balance(who) -> int:
    last = LedgerEntry.objects.filter(participant=who).order_by("-seq").first()
    return 0 if last is None else last.balance_after


def given(world, **fields):
    world.pool(definition(**fields))
    return world.assigned()


@pytest.mark.srs("AT-CHL-05", "FR-CHL-7e", "FR-CHL-18")
def test_at_chl_05_accepting_a_free_challenge_writes_no_entry(world):
    who, row = given(world)
    before = balance(who)
    done = world.act(who, row, "accept")["challenge"]
    assert done["state"] == "COMPLETION_PENDING" and done["accepted_at"]
    assert entries_of(row) == [] and balance(who) == before  # accepting earns nothing and costs nothing
    assert reload(row).acceptance_fee_entry_id is None


@pytest.mark.srs("AT-CHL-06", "FR-CHL-8")
def test_at_chl_06_the_fee_is_debited_with_the_acceptance(world):
    who, row = given(world, **FEE)
    before = balance(who)
    world.act(who, row, "accept")
    assert entries_of(row) == [("CHALLENGE_ACCEPT_FEE", 5)] and balance(who) == before - 5
    row = reload(row)
    entry = LedgerEntry.objects.get(pk=row.acceptance_fee_entry_id)
    assert entry.idempotency_key == f"CHALLENGE_ACCEPT_FEE:challenge_assignment:{row.pk}:{who.pk}"
    assert AuditLog.objects.get(action="challenges.accepted").metadata["fee"] == 5
    # a second accept is refused and debits nothing
    assert world.act(who, row, "accept", status=409)["code"] == "CHALLENGE_ALREADY_RESOLVED"
    assert entries_of(row) == [("CHALLENGE_ACCEPT_FEE", 5)]
    assert ledger_verify.problems(strict_corrections=True) == []


@pytest.mark.srs("AT-CHL-07", "FR-CHL-9")
def test_at_chl_07_too_few_coins_refuses_the_acceptance(world):
    who, row = given(world, is_free=False, acceptance_fee=100_000)
    assert world.act(who, row, "accept", status=409)["code"] == "INSUFFICIENT_COINS"
    row = reload(row)
    assert row.state == "ASSIGNED" and row.accepted_at is None and entries_of(row) == []


@pytest.mark.srs("FR-CHL-19", scope="infrastructure")
def test_a_payment_challenge_waits_in_payment_pending(world):
    event = world.event_row(paid=True)
    who, row = given(world, requires_registration=True, requires_payment=True, required_event_id=event.pk)
    done = world.act(who, row, "accept")["challenge"]
    assert done["state"] == "PAYMENT_PENDING"
    assert done["unmet"] == ["REGISTRATION", "PAYMENT", "VERIFICATION"]
    assert done["required_event"] == {"slug": event.slug, "title": event.title}


@pytest.mark.srs("AT-CHL-11", "FR-CHL-16")
def test_at_chl_11_accepting_at_the_deadline_is_refused_and_the_challenge_expires(world, at):
    who, row = given(world, **FEE)
    at(1, 10, 30)  # exactly the deadline
    assert world.act(who, row, "accept", status=409)["code"] == "CHALLENGE_DEADLINE_PASSED"
    row = reload(row)
    assert row.state == "EXPIRED" and entries_of(row) == []  # the mark committed, then the refusal


@pytest.mark.srs("AT-CHL-09", "FR-CHL-17")
def test_at_chl_09_rejecting_is_final_and_brings_no_replacement(world):
    world.pool(definition(name="One"), definition(name="Two"))
    PlatformSettings.objects.filter(pk=1).update(challenge_daily_allowance=3)
    who, row = world.assigned()
    done = world.act(who, row, "reject")["challenge"]
    assert done["state"] == "REJECTED" and done["rejected_after_accept"] is False
    assert world.act(who, row, "accept", status=409)["code"] == "CHALLENGE_ALREADY_RESOLVED"
    assert world.act(who, row, "reject", status=409)["code"] == "CHALLENGE_ALREADY_RESOLVED"
    world.approved(who)
    from apps.challenges import assignment

    assignment.process_due()
    assert ChallengeAssignment.objects.filter(participant=who).count() == 1


@pytest.mark.srs("AT-CHL-08d", "FR-CHL-10", "ED-13")
@pytest.mark.parametrize("state", ["plain", "payment"])
def test_at_chl_08d_withdrawing_after_accepting_keeps_the_fee(world, state):
    extra = {}
    if state == "payment":
        event = world.event_row(paid=True)
        extra = {"requires_registration": True, "requires_payment": True, "required_event_id": event.pk}
    who, row = given(world, **FEE, **extra)
    world.act(who, row, "accept")
    after_fee = balance(who)
    done = world.act(who, row, "reject")["challenge"]
    assert done["state"] == "REJECTED" and done["rejected_after_accept"] is True
    assert entries_of(row) == [("CHALLENGE_ACCEPT_FEE", 5)] and balance(who) == after_fee
    assert AuditLog.objects.get(action="challenges.rejected").metadata["after_accept"] is True


@pytest.mark.srs("ED-13", scope="infrastructure")
@pytest.mark.parametrize("state", ["UNDER_REVIEW", "COMPLETED", "evidence"])
def test_withdrawing_is_refused_once_evidence_or_completion_exists(world, state):
    who, row = given(world)
    world.act(who, row, "accept")
    values = {"evidence_submitted_at": ist(1, 10, 5)}
    if state != "evidence":
        values = {"state": state}
    ChallengeAssignment.objects.filter(pk=row.pk).update(**values)
    assert world.act(who, row, "reject", status=409)["code"] == "CHALLENGE_ALREADY_RESOLVED"


@pytest.mark.srs("AT-CHL-08d", "FR-CHL-10", "ED-13")
def test_at_chl_08d_a_missed_acceptance_deadline_expires_with_no_entry_and_no_refund(world, at):
    who, row = given(world, **FEE)
    before = balance(who)
    at(1, 10, 29)
    assert sweep.expire_due() == 0
    at(1, 10, 30)
    assert sweep.expire_due() == 1 and sweep.expire_due() == 0
    assert reload(row).state == "EXPIRED" and entries_of(row) == [] and balance(who) == before
    assert AuditLog.objects.get(action="challenges.expired").actor_role == "SYSTEM"


@pytest.mark.srs("AT-CHL-17", "AT-CHL-08", "AT-CHL-08d", "FR-CHL-23", "FR-CHL-10")
@pytest.mark.parametrize("needs", ["nothing", "registration", "payment"])
def test_at_chl_17_an_unmet_challenge_fails_at_the_deadline_and_the_fee_stays(world, at, needs):
    extra = {}
    if needs != "nothing":
        event = world.event_row(paid=needs == "payment")
        extra = {
            "requires_registration": True,
            "required_event_id": event.pk,
            "requires_payment": needs == "payment",
        }
    who, row = given(world, **FEE, **extra)
    world.act(who, row, "accept")
    paid = balance(who)
    at(1, 12, 1)  # past the deadline, inside the receipt margin
    assert sweep.fail_due() == 0
    shown = world.current(who)[0]
    assert shown["past_deadline"] is True and shown["can_reject"] is False
    assert world.act(who, row, "reject", status=409)["code"] == "CHALLENGE_DEADLINE_PASSED"
    at(1, 12, 2)
    assert sweep.fail_due() == 1 and sweep.fail_due() == 0
    row = reload(row)
    assert (row.state, row.failure_reason) == ("FAILED", "DEADLINE_PASSED")
    assert entries_of(row) == [("CHALLENGE_ACCEPT_FEE", 5)] and balance(who) == paid


@pytest.mark.srs("FR-CHL-23", scope="infrastructure")
def test_a_registered_deferral_postpones_the_failure(world, at, monkeypatch):
    who, row = given(world)
    world.act(who, row, "accept")
    monkeypatch.setattr(conditions, "_DEFERRALS", [lambda a: True])
    at(1, 13, 0)
    assert sweep.fail_due() == 0
    row = reload(row)
    assert row.state == "COMPLETION_PENDING" and row.sweep_deferred_at == ist(1, 13, 0)


@pytest.mark.srs("FR-CHL-23", scope="infrastructure")
def test_under_review_is_not_failed_by_the_sweep(world, at):
    who, row = given(world)
    world.act(who, row, "accept")
    ChallengeAssignment.objects.filter(pk=row.pk).update(state="UNDER_REVIEW")
    at(2, 10, 0)
    assert sweep.fail_due() == 0 and reload(row).state == "UNDER_REVIEW"


@pytest.mark.srs("FR-CHL-27", scope="infrastructure")
@pytest.mark.parametrize("end", ["reject", "expire"])
def test_a_finished_assignment_can_never_move_again_even_in_the_database(world, at, end):
    who, row = given(world)
    if end == "reject":
        world.act(who, row, "reject")
    else:
        at(1, 11, 0)
        sweep.expire_due()
    for state in ("ASSIGNED", "COMPLETION_PENDING", "COMPLETED", "REWARDED"):
        with pytest.raises(DatabaseError), transaction.atomic():
            ChallengeAssignment.objects.filter(pk=row.pk).update(state=state)
    with pytest.raises(DatabaseError), transaction.atomic():
        ChallengeAssignment.objects.filter(pk=row.pk).update(evidence_submitted_at=ist(1, 11, 0))


@pytest.mark.srs("FR-CNT-13")
def test_the_reminder_goes_once_at_the_configured_lead(world, at):
    PlatformSettings.objects.filter(pk=1).update(challenge_reminder_minutes=45)
    who, row = given(world)
    at(1, 11, 30)
    assert sweep.remind_due() == 0  # not accepted: no reminder
    at(1, 10, 1)
    world.act(who, row, "accept")
    at(1, 11, 14)
    assert sweep.remind_due() == 0
    at(1, 11, 15)
    assert sweep.remind_due() == 1 and sweep.remind_due() == 0
    email = EmailLog.objects.get(template="challenge_deadline_reminder")
    assert reload(row).reminder_email_id == email.pk
    body = templates.render(email).body
    assert row.ref in body and "Visit the stall" in body and "12:00" in body


@pytest.mark.srs("FR-CHL-16", "FR-API-19", scope="infrastructure")
def test_only_the_owner_participant_reaches_an_assignment(world):
    who, row = given(world)
    other = world.registered()
    assert world.current(other) == []
    for action in ("accept", "reject"):
        assert world.act(other, row, action, status=404)["code"] == "NOT_FOUND"
    missing = call(signed_in(who), "POST", "/api/challenges/CA-00000000/accept", {})
    assert missing.status_code == 404
    for role in (Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER, Role.VOLUNTEER):
        staff = person(role)
        assert call(signed_in(staff), "GET", "/api/challenges/current").status_code == 403
        assert call(signed_in(staff), "POST", f"/api/challenges/{row.ref}/accept", {}).status_code == 403
    extra = call(signed_in(who), "POST", f"/api/challenges/{row.ref}/accept", {"fee": 0})
    assert extra.status_code == 400
    assert reload(row).state == "ASSIGNED"


@pytest.mark.srs("FR-CHL-9", scope="infrastructure")
def test_an_account_that_is_no_longer_active_cannot_accept(world):
    who, row = given(world)
    api = signed_in(who)
    Account.objects.filter(pk=who.pk).update(state=AccountState.SUSPENDED)
    done = call(api, "POST", f"/api/challenges/{row.ref}/accept", {})
    assert done.status_code in (401, 403), done.content
    assert reload(row).state == "ASSIGNED"


@pytest.mark.srs("FR-CHL-14", "ED-14", scope="infrastructure")
def test_the_three_settings_are_admin_editable_and_bounded(world):
    admin = signed_in(world.admin)
    config = call(admin, "GET", "/api/admin/config").json()
    assert [
        config["config"][k]
        for k in ("challenge_min_window_minutes", "challenge_daily_allowance", "challenge_reminder_minutes")
    ] == [60, 1, 60]
    body = {"version": config["version"], "reason": "Test", "challenge_daily_allowance": 0}
    assert call(admin, "PATCH", "/api/admin/config", body).status_code == 400
    body["challenge_daily_allowance"] = 2
    done = call(admin, "PATCH", "/api/admin/config", body)
    assert done.status_code == 200 and done.json()["config"]["challenge_daily_allowance"] == 2
    assert PlatformSettings.objects.get(pk=1).challenge_daily_allowance == 2


def _verify(world, row, decision: str):
    body = {"decision": decision, "reason": "Checked at the stall"}
    done = call(signed_in(world.sqm), "POST", f"/api/staff/challenges/assignments/{row.ref}/verify", body)
    assert done.status_code == 200, done.content
    return done.json()["assignment"]


@pytest.mark.srs("AT-CHL-08d", "FR-CHL-10")
def test_at_chl_08d_a_challenge_failed_at_review_keeps_the_fee(world):
    """The "fails the challenge" case of FR-CHL-10, with a paid fee: no reward and no return entry."""
    who, row = given(world, **FEE)
    world.act(who, row, "accept")
    after_fee = balance(who)
    assert _verify(world, row, "FAIL")["state"] == "FAILED"
    row = reload(row)
    assert (row.state, row.failure_reason) == ("FAILED", "REVIEW_FAILED")
    sweep.fail_due()
    sweep.expire_due()
    assert entries_of(row) == [("CHALLENGE_ACCEPT_FEE", 5)] and balance(who) == after_fee
    assert ledger_verify.problems(strict_corrections=True) == []


@pytest.mark.srs("AT-CHL-08c", "FR-CHL-7c")
def test_at_chl_08c_the_fee_and_the_reward_are_two_separate_ledger_entries(world):
    who, row = given(world, **FEE)
    before = balance(who)
    world.act(who, row, "accept")
    assert _verify(world, row, "COMPLETE")["state"] == "REWARDED"
    assert entries_of(row) == [("CHALLENGE_ACCEPT_FEE", 5), ("CHALLENGE_REWARD", 8)]  # never 3 net
    row = reload(row)
    assert row.acceptance_fee_entry_id != row.reward_entry_id
    fee = LedgerEntry.objects.get(pk=row.acceptance_fee_entry_id)
    reward = LedgerEntry.objects.get(pk=row.reward_entry_id)
    assert (fee.balance_effect, reward.balance_effect) == (-5, 8) and balance(who) == before + 3
    assert ledger_verify.problems(strict_corrections=True) == []


@pytest.mark.srs("FR-CHL-28")
def test_a_challenge_reward_is_reversed_by_a_linked_entry_an_admin_approves(world):
    """Through the ordinary correction routes: a Coin Manager asks, an Admin approves; nothing is deleted."""
    who, row = given(world, **FEE)
    world.act(who, row, "accept")
    before = balance(who)
    _verify(world, row, "COMPLETE")
    row = reload(row)
    reward = LedgerEntry.objects.get(pk=row.reward_entry_id)
    count = LedgerEntry.objects.count()

    asked = call(
        signed_in(person(Role.COIN_MANAGER)),
        "POST",
        "/api/admin/coins/reversals",
        {"transaction_id": reward.ref, "reason": "Awarded in error"},
        idempotency_key="chl28-reversal-1",
    )
    assert asked.status_code == 202, asked.content
    assert LedgerEntry.objects.count() == count  # nothing moves before the approval
    pending = ReversalRequest.objects.get(target_entry_id=reward.pk)
    approved = call(
        signed_in(world.admin), "POST", f"/api/admin/coins/reversals/{pending.ref}/approve", {}
    )
    assert approved.status_code == 200, approved.content

    reversal = LedgerEntry.objects.get(type="REVERSAL", linked_entry_id=reward.pk)
    assert (reversal.amount, reversal.balance_effect) == (8, -8) and balance(who) == before
    assert LedgerEntry.objects.filter(pk=reward.pk, type="CHALLENGE_REWARD", amount=8).exists()
    assert entries_of(row) == [("CHALLENGE_ACCEPT_FEE", 5), ("CHALLENGE_REWARD", 8)]  # the fee stays
    assert ledger_verify.problems(strict_corrections=True) == []
    call_command("challenges_verify", stdout=io.StringIO())
