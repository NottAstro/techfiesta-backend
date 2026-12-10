"""AT-PAY-15, FR-LDG-16, FR-RBAC-5 (4.4b plan sections 3.4, 11; AJ-5 to AJ-8, AJ-10; SD-114 (3)).

A Coin Manager's adjustment above the Admin's threshold waits for an Admin, moves no coin and holds none
while it waits, and the rule is judged once, at request time.

Service-level: the services take the same path as the routes (`test_correction_permissions.py` drives the
routes). The boundaries are tested at the threshold, one above it, unset, zero and 10^9."""

from __future__ import annotations

import pytest

from apps.audit.models import AuditLog
from apps.core.errors import ErrorCode
from apps.ledger.models import AdjustmentRequest, Hold, LedgerEntry
from apps.ledger.selectors import balance_row
from apps.ledger.types import EntryType
from tests.ledger.correction_helpers import (
    Snapshot,
    adjust,
    admin,
    approve,
    entry_audits,
    fresh,
    manager,
    refused,
    reject,
    set_threshold,
)
from tests.ledger.helpers import cid, credit, make_participant, posting, src, state_of

pytestmark = pytest.mark.django_db


@pytest.fixture
def participant():
    account = make_participant()
    credit(account, 1000)
    return account


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", "FR-RBAC-5")
def test_a_coin_manager_credit_above_the_threshold_waits_moves_nothing_and_holds_nothing(participant):
    """AT-PAY-15. Mutation (expected, not yet run): the service posting the entry before the approval fails
    the unchanged balance, entry count and `coins.entry_written` count below."""
    boss, clerk = admin(), manager()
    set_threshold(boss, 100)
    before = state_of(participant)
    available = balance_row(participant.pk).available_balance
    entries, written = LedgerEntry.objects.count(), entry_audits(participant)

    waiting = adjust(clerk, participant, amount=101)

    assert (waiting.status, waiting.replayed, waiting.entry) == (202, False, None)
    row = fresh(waiting.request)
    assert (row.state, row.approval_required, row.threshold_seen, row.requested_role) == (
        "PENDING_APPROVAL",
        True,
        100,
        "COIN_MANAGER",
    )
    assert (row.applied_entry_id, row.decided_by_id, row.decided_at, row.decision_reason) == (
        None,
        None,
        None,
        "",
    )
    assert state_of(participant) == before  # balance, held and last_seq: nothing moved
    assert balance_row(participant.pk).available_balance == available  # and no hold lowered it (AJ-10)
    assert Hold.objects.filter(participant=participant).count() == 0
    assert LedgerEntry.objects.count() == entries and entry_audits(participant) == written
    assert AuditLog.objects.filter(action="coins.adjustment_requested", participant=participant).count() == 1

    approved = approve(boss, waiting)

    assert (approved.status, approved.entry.type, approved.entry.amount) == (200, "MANUAL_CREDIT", 101)
    assert state_of(participant)[0] == before[0] + 101  # the balance moved once
    assert LedgerEntry.objects.count() == entries + 1 and entry_audits(participant) == written + 1
    done = fresh(waiting.request)
    assert (done.state, done.decided_by_id, done.applied_entry_id) == ("APPLIED", boss.pk, approved.entry.id)
    posted = LedgerEntry.objects.get(pk=approved.entry.id)  # AJ-9: the approving Admin is the entry's actor
    assert (posted.reason, posted.actor_id, posted.actor_type) == ("Goodwill gesture", boss.pk, "STAFF")


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", "FR-RBAC-5")
@pytest.mark.parametrize(
    ("threshold", "amount", "waits"),
    [
        (100, 100, False),  # "exceeds" means strictly more (SD-114 (3))
        (100, 101, True),
        (100, 1, False),
        (None, 1, True),  # unset: every Coin Manager adjustment waits
        (0, 1, True),  # a threshold of zero makes every one wait too
        (10**9, 10**9, False),
    ],
)
def test_the_coin_manager_boundary_is_strictly_greater_than_the_threshold(
    participant, threshold, amount, waits
):
    """AT-PAY-15 boundaries. Mutation (expected, not yet run): `>=` for `>` makes the (100, 100) case wait,
    which fails the 201 expectation (the database CHECK `ledger_adjreq_approval_rule` would also refuse the
    stored row, N-1)."""
    set_threshold(admin(), threshold)
    outcome = adjust(manager(), participant, amount=amount)
    assert (outcome.status, outcome.request.approval_required) == ((202, True) if waits else (201, False))
    assert (outcome.entry is None) is waits


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", "FR-RBAC-5")
@pytest.mark.parametrize("threshold", [None, 100])
def test_an_admins_own_adjustment_applies_at_once_at_any_amount(participant, threshold):
    """SD-114 (3): no second Admin. The Admin at 10^9 gives 201 with the threshold unset or low."""
    set_threshold(admin(), threshold)
    boss = admin()
    outcome = adjust(boss, participant, amount=10**9)
    assert (outcome.status, outcome.request.approval_required, outcome.request.state) == (
        201,
        False,
        "APPLIED",
    )
    assert (outcome.entry.type, outcome.entry.amount) == ("MANUAL_CREDIT", 10**9)
    row = fresh(outcome.request)
    assert (row.decided_by_id, row.applied_entry_id) == (
        None,
        outcome.entry.id,
    )  # nobody decided: no approval


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", "FR-RBAC-5")
def test_a_debit_above_the_threshold_waits_like_a_credit(participant):
    set_threshold(admin(), 100)
    waiting = adjust(manager(), participant, kind="MANUAL_DEBIT", amount=101)
    assert waiting.status == 202 and state_of(participant)[0] == 1000
    assert adjust(manager(), participant, kind="MANUAL_DEBIT", amount=100).status == 201
    assert state_of(participant)[0] == 900


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16")
def test_a_request_is_judged_once_so_a_later_threshold_rise_does_not_free_it(participant):
    """AJ-6. The request keeps the threshold it was judged against, and the Admin still decides it."""
    boss = admin()
    set_threshold(boss, 100)
    waiting = adjust(manager(), participant, amount=150)
    assert waiting.status == 202
    set_threshold(boss, 1000)  # 150 is now below the threshold
    assert fresh(waiting.request).state == "PENDING_APPROVAL"
    assert fresh(waiting.request).threshold_seen == 100  # what it was judged against, not what it is now
    approved = approve(boss, waiting)
    assert (approved.status, approved.entry.amount) == (200, 150)


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", "AT-PAY-17")
def test_a_rejection_needs_a_reason_and_records_it_and_moves_nothing(participant):
    boss = admin()
    waiting = adjust(manager(), participant, amount=40)
    still = Snapshot(participant)
    for bad in (None, "", "   "):
        error = refused(lambda bad=bad: reject(boss, waiting, reason=bad))
        assert (error.status, error.code, list(error.errors)) == (
            400,
            ErrorCode.VALIDATION_FAILED,
            ["reason"],
        )
    assert still.unchanged() and fresh(waiting.request).state == "PENDING_APPROVAL"

    rejected = reject(boss, waiting, reason="Not covered by the policy")

    assert (rejected.status, rejected.entry) == (200, None)
    row = fresh(waiting.request)
    assert (row.state, row.decided_by_id, row.decision_reason) == (
        "REJECTED",
        boss.pk,
        "Not covered by the policy",
    )
    assert (row.applied_entry_id, state_of(participant)[0]) == (None, 1000)
    record = AuditLog.objects.get(action="coins.adjustment_rejected", participant=participant)
    assert (record.actor_id, record.reason, record.previous_status, record.new_status) == (
        boss.pk,
        "Not covered by the policy",
        "PENDING_APPROVAL",
        "REJECTED",
    )


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16")
def test_a_pending_debit_is_checked_for_funds_at_the_request_and_again_at_approval(participant):
    """AJ-10. An early 409 at the request; with authority at approval the request stays pending. Mutation
    (expected, not yet run): placing a hold for the pending debit fails the unchanged-available line in the
    first test (N-6)."""
    boss, clerk = admin(), manager()
    early = Snapshot(participant)
    error = refused(lambda: adjust(clerk, participant, kind="MANUAL_DEBIT", amount=5000))
    assert (error.status, error.code, list(error.errors)) == (409, ErrorCode.INSUFFICIENT_COINS, ["amount"])
    assert early.unchanged() and AdjustmentRequest.objects.count() == 0  # not stored at all

    waiting = adjust(clerk, participant, kind="MANUAL_DEBIT", amount=800)  # 202: no threshold set
    assert waiting.status == 202
    with posting([participant]) as session:  # the funds are spent meanwhile
        session.debit(
            participant=participant.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=500,
            source=src(),
            correlation_id=cid(),
        )
    later = Snapshot(participant)
    error = refused(lambda: approve(boss, waiting))
    assert (error.status, error.code, list(error.errors)) == (409, ErrorCode.INSUFFICIENT_COINS, ["amount"])
    assert later.unchanged() and fresh(waiting.request).state == "PENDING_APPROVAL"
    assert state_of(participant)[0] == 500  # the spend stood; the debit did not post
