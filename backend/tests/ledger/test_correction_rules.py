"""FR-RBAC-5, FR-LDG-13, FR-LDG-15, FR-LDG-16, FR-LDG-17 (4.4b plan 5.2, 9, 11; AJ-7, AJ-11, AJ-13).

Both halves of the approval rule for every kind, the account states and the cut-off (SD-114 (2), SD-115:
corrections apply in every state and after the cut-off), the linked-entry and reversal-target rules, and
the refusals, each of which writes nothing. PENDING_APPROVAL participants are tested here, at service
level (review L-5): such an account has no Unique User ID in production, so it is not reachable through
the API lookup."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from apps.accounts.models import AccountState
from apps.core.errors import ErrorCode
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType, HoldKind
from tests.ledger.correction_helpers import (
    Snapshot,
    adjust,
    admin,
    approve,
    manager,
    refused,
    reverse,
    set_threshold,
)
from tests.ledger.helpers import (
    Actor,
    cid,
    credit,
    hold,
    make_participant,
    posting,
    seconds_from_now,
    set_coin_expiry,
    src,
    state_of,
)

pytestmark = pytest.mark.django_db

STATES = [
    AccountState.ACTIVE,
    AccountState.SUSPENDED,
    AccountState.PENDING_OTP,
    AccountState.PENDING_APPROVAL,
    AccountState.REJECTED,
]


def _kinds(participant, funding):
    """The three adjustment kinds as keyword sets for `adjust`, the linked one correcting `funding`."""
    return [
        {"kind": "MANUAL_CREDIT"},
        {"kind": "MANUAL_DEBIT"},
        {"kind": "ADJUSTMENT", "direction": "CREDIT", "linked": funding.ref},
    ]


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-13", "FR-LDG-16")
def test_both_halves_of_the_rule_hold_for_every_kind():
    """Mutation (expected, not yet run): skipping the threshold for the linked ADJUSTMENT (AJ-7) lets a Coin
    Manager apply an over-threshold ADJUSTMENT at once, which fails the 202 line."""
    participant = make_participant()
    funding = credit(participant, 1000)
    set_threshold(admin(), 100)
    for kind in _kinds(participant, funding):
        assert adjust(manager(), participant, amount=100, **kind).status == 201, kind  # at the threshold
        assert adjust(manager(), participant, amount=101, **kind).status == 202, kind  # above it
        assert adjust(admin(), participant, amount=101, **kind).status == 201, kind  # an Admin: any amount
    reversible = credit(participant, 5, EntryType.WINNER_REWARD)
    assert reverse(manager(), reversible.ref).status == 202  # a reversal: always waits
    other = credit(participant, 5, EntryType.WINNER_REWARD)
    assert reverse(admin(), other.ref).status == 201


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-13", "FR-LDG-15", "FR-LDG-16")
@pytest.mark.parametrize("state", STATES)
def test_corrections_apply_in_every_account_state_and_a_waiting_one_is_approved_in_every_state(state):
    """SD-115, SD-114 (2). The rule follows the entry type, not the participant's state (L-5)."""
    participant = make_participant(state)
    funding = credit(participant, 1000)
    boss = admin()
    for kind in _kinds(participant, funding):
        before = state_of(participant)
        assert adjust(boss, participant, amount=7, **kind).status == 201, (state, kind)
        assert state_of(participant)[2] == before[2] + 1, (state, kind)
        waiting = adjust(manager(), participant, amount=7, **kind)  # no threshold: waits
        assert waiting.status == 202
        assert approve(boss, waiting).status == 200, (state, kind)
    target = credit(participant, 5, EntryType.WINNER_REWARD)
    assert reverse(boss, target.ref).status == 201


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-13", "FR-LDG-15")
def test_corrections_apply_after_the_coin_expiry_cut_off():
    """SD-114 (2): after the cut-off every new participant spend is refused, while staff corrections apply."""
    participant = make_participant()
    funding = credit(participant, 1000)
    set_coin_expiry(seconds_from_now(-60))
    boss = admin()
    for kind in _kinds(participant, funding):
        assert adjust(boss, participant, amount=7, **kind).status == 201, kind
    assert adjust(boss, participant, kind="MANUAL_DEBIT", amount=7).entry.type == "MANUAL_DEBIT"
    target = credit(participant, 5, EntryType.WINNER_REWARD)
    assert reverse(boss, target.ref).status == 201


@pytest.mark.srs("FR-LDG-13", "FR-LDG-15")
def test_the_linked_entry_and_the_participant_are_checked_before_anything_is_written():
    """AJ-7, AJ-13. Each refusal leaves every table and the balance as they were."""
    participant, other = make_participant(), make_participant()
    credit(participant, 100)
    foreign = credit(other, 100)
    placed = hold(participant, 10, HoldKind.REDEMPTION)  # its entry moved no coins
    nothing = Snapshot(participant)
    boss = admin()

    error = refused(
        lambda: adjust(boss, participant, kind="ADJUSTMENT", direction="DEBIT", linked=foreign.ref)
    )
    assert (error.status, list(error.errors)) == (
        409,
        ["linked_transaction_id"],
    )  # another participant's entry
    zero_effect = LedgerEntry.objects.get(pk=placed.hold_entry_id)
    error = refused(
        lambda: adjust(boss, participant, kind="ADJUSTMENT", direction="DEBIT", linked=zero_effect.ref)
    )
    assert (error.status, list(error.errors)) == (409, ["linked_transaction_id"])  # it moved no coins
    error = refused(
        lambda: adjust(boss, participant, kind="ADJUSTMENT", direction="DEBIT", linked="TX-ZZZZZZZZ")
    )
    assert error.status == 404  # a well-formed reference naming nothing
    error = refused(
        lambda: adjust(boss, participant, kind="ADJUSTMENT", direction=None, linked="TX-ZZZZZZZZ")
    )
    assert (error.status, list(error.errors)) == (400, ["direction"])
    error = refused(lambda: adjust(boss, participant, kind="MANUAL_CREDIT", direction="CREDIT"))
    assert (error.status, list(error.errors)) == (400, ["direction"])  # only an ADJUSTMENT has one
    error = refused(lambda: adjust(boss, participant, kind="MANUAL_CREDIT", linked=foreign.ref))
    assert (error.status, list(error.errors)) == (400, ["linked_transaction_id"])
    error = refused(lambda: adjust(boss, participant, kind="NOPE"))
    assert (error.status, list(error.errors)) == (400, ["kind"])
    ghost = SimpleNamespace(unique_user_id="TF26-ZZZZZZZZ")  # a well-formed ID that names no account
    assert refused(lambda: adjust(boss, ghost)).status == 404
    assert nothing.unchanged()


@pytest.mark.srs("FR-LDG-13", "FR-LDG-17", "FR-LDG-18", scope="infrastructure")
def test_only_entries_that_moved_coins_through_the_ordinary_path_can_be_reversed_here():
    """AJ-11. A top-up reversal, an expiry, a reversal and a zero-effect entry are refused with 409 and
    `errors.transaction_id`; none of them is reversed (and `reverse()` would have replayed, review L-3)."""
    participant = make_participant()
    topup = credit(participant, 100)
    credit(participant, 50)
    with posting([participant], Actor.system()) as session:
        expiry = session.debit(
            participant=participant.pk,
            type=EntryType.EXPIRY,
            amount=5,
            source=src(),
            correlation_id=cid(),
        )
        topup_reversal = session.reverse(
            entry_id=topup.id,
            correlation_id=cid(),
            reason="Chargeback",
            type=EntryType.TOPUP_REVERSAL,
        )
    placed = hold(participant, 10, HoldKind.REDEMPTION)
    reversed_once = credit(participant, 9, EntryType.WINNER_REWARD)
    boss = admin()
    done = reverse(boss, reversed_once.ref)
    nothing = Snapshot(participant)
    for ref in (
        topup_reversal.ref,
        expiry.ref,
        done.entry.ref,
        LedgerEntry.objects.get(pk=placed.hold_entry_id).ref,
        reversed_once.ref,
    ):
        error = refused(lambda ref=ref: reverse(boss, ref))
        assert (error.status, error.code, list(error.errors)) == (
            409,
            ErrorCode.VALIDATION_FAILED,
            ["transaction_id"],
        )
    assert refused(lambda: reverse(boss, "TX-ZZZZZZZZ")).status == 404
    assert nothing.unchanged()
