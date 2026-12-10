"""AT-PAY-16, FR-LDG-17, FR-LDG-14, FR-RBAC-5 (4.4b plan 11; AJ-8, AJ-11; SD-114 (3)).

A Coin Manager can never reverse a settled transaction on their own: the request is held, whatever the
amount and whatever the threshold, and only an Admin's approval writes the REVERSAL. The decider is never
the requester; only the requester cancels."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.core.errors import ErrorCode
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from tests.ledger.correction_helpers import (
    Snapshot,
    admin,
    approve,
    cancel,
    fresh,
    manager,
    refused,
    reject,
    reverse,
    set_threshold,
)
from tests.ledger.helpers import credit, make_participant, state_of

pytestmark = pytest.mark.django_db


@pytest.fixture
def settled():
    """A participant with 100 coins and a settled 1-coin entry to reverse."""
    participant = make_participant()
    credit(participant, 100)
    return participant, credit(participant, 1, EntryType.QUEST_REWARD)


def _entry_row(entry) -> dict:
    return LedgerEntry.objects.filter(pk=entry.id).values().get()


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17", "FR-RBAC-5")
def test_a_coin_manager_reversal_waits_even_with_the_highest_threshold_and_a_one_coin_entry(settled):
    """AT-PAY-16. Mutation (expected, not yet run): applying a reversal at once for a Coin Manager under the
    threshold posts a REVERSAL entry, which fails the zero-REVERSAL count below."""
    participant, target = settled
    set_threshold(admin(), 10**9)
    before = state_of(participant)

    waiting = reverse(manager(), target.ref)

    assert (waiting.status, waiting.entry) == (202, None)
    row = fresh(waiting.request)
    assert (row.state, row.approval_required, row.amount, row.requested_role) == (
        "PENDING_APPROVAL",
        True,
        1,
        "COIN_MANAGER",
    )
    assert LedgerEntry.objects.filter(participant=participant, type="REVERSAL").count() == 0
    assert state_of(participant) == before


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17", "FR-RBAC-5")
def test_a_coin_manager_can_neither_approve_nor_reject_and_the_request_stays_waiting(settled):
    participant, target = settled
    clerk, other_clerk = manager(), manager()
    waiting = reverse(clerk, target.ref)
    nothing_moved = Snapshot(participant)
    for decide in (approve, reject):
        for who in (clerk, other_clerk):  # the requester and any other Coin Manager
            error = refused(lambda who=who, decide=decide: decide(who, waiting))
            assert (error.status, error.code) == (403, ErrorCode.FORBIDDEN)
    assert nothing_moved.unchanged() and fresh(waiting.request).state == "PENDING_APPROVAL"


@pytest.mark.srs("AT-PAY-16", "AT-PAY-14", "FR-LDG-17", "FR-LDG-14")
def test_an_admins_approval_writes_the_reversal_and_leaves_the_original_untouched(settled):
    participant, target = settled
    boss = admin()
    waiting = reverse(manager(), target.ref, reason="Entered twice")
    original = _entry_row(target)

    approved = approve(boss, waiting, note="Checked against the desk log")

    assert (approved.status, approved.replayed) == (200, False)
    posted = LedgerEntry.objects.get(pk=approved.entry.id)
    assert (posted.type, posted.direction, posted.amount, posted.balance_effect) == (
        "REVERSAL",
        "DEBIT",
        1,
        -1,
    )
    assert (posted.linked_entry_id, posted.reverses_id) == (target.id, target.id)
    assert (posted.reason, posted.actor_id, posted.actor_type) == ("Entered twice", boss.pk, "STAFF")
    assert _entry_row(target) == original  # byte-identical: an entry is never changed (FR-LDG-14)
    row = fresh(waiting.request)
    assert (row.state, row.decided_by_id, row.applied_entry_id) == ("APPLIED", boss.pk, posted.pk)
    assert row.decision_reason == "Checked against the desk log"
    assert state_of(participant)[0] == 100  # 101 - 1
    approval = AuditLog.objects.get(action="coins.reversal_approved", participant=participant)
    written = AuditLog.objects.get(action="coins.entry_written", target_id=posted.ref)
    assert approval.correlation_id == written.correlation_id  # one id spans the approval and its entry


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17")
def test_an_admins_own_reversal_applies_at_once(settled):
    participant, target = settled
    done = reverse(admin(), target.ref)
    assert (done.status, done.request.state, done.request.approval_required) == (201, "APPLIED", False)
    assert (done.entry.type, done.entry.balance_effect) == ("REVERSAL", -1)
    assert state_of(participant)[0] == 100


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17", "FR-RBAC-5")
def test_a_coin_manager_promoted_to_admin_cannot_approve_their_own_request(settled):
    """AJ-8, K-3. Mutation (expected, not yet run): without the self-decision check the approval posts, and
    `ledger_adjreq_state_shape` / `ledger_revreq_state_shape` (decider <> requester) refuses the update as a
    500 (N-4)."""
    participant, target = settled
    clerk = manager()
    waiting = reverse(clerk, target.ref)
    Account.objects.filter(pk=clerk.pk).update(role=Role.ADMIN)
    nothing_moved = Snapshot(participant)
    for decide in (approve, reject):
        error = refused(lambda decide=decide: decide(clerk, waiting))
        assert (error.status, error.code) == (403, ErrorCode.FORBIDDEN)
    assert nothing_moved.unchanged() and fresh(waiting.request).state == "PENDING_APPROVAL"


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17")
def test_only_the_requester_cancels_and_a_cancel_is_the_requesters_own_decision(settled):
    participant, target = settled
    clerk, other_clerk, boss = manager(), manager(), admin()
    waiting = reverse(clerk, target.ref)
    for stranger in (other_clerk, boss):
        error = refused(lambda stranger=stranger: cancel(stranger, waiting))
        assert (error.status, error.code) == (403, ErrorCode.FORBIDDEN)
    error = refused(lambda: cancel(clerk, waiting, reason="  "))
    assert (error.status, list(error.errors)) == (400, ["reason"])
    assert fresh(waiting.request).state == "PENDING_APPROVAL"

    cancelled = cancel(clerk, waiting, reason="Raised against the wrong entry")

    assert (cancelled.status, cancelled.entry) == (200, None)
    row = fresh(waiting.request)
    assert (row.state, row.decided_by_id, row.decision_reason) == (
        "CANCELLED",
        clerk.pk,
        "Raised against the wrong entry",
    )
    assert AuditLog.objects.filter(action="coins.reversal_cancelled", participant=participant).count() == 1
    again = reverse(clerk, target.ref, reason="Raised against the right entry")  # the target is free again
    assert again.status == 202
