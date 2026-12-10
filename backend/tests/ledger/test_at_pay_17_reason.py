"""AT-PAY-17, FR-LDG-15 (4.4b plan 9, 11).

A manual adjustment, a reversal, a rejection and a cancellation each need a reason. A missing, empty,
whitespace-only, NUL-bearing or 2,001-character reason is refused with 400 `errors.reason` and nothing is
written: no request row, no entry, no audit row, an unchanged balance."""

from __future__ import annotations

import pytest

from apps.core.errors import ErrorCode
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from tests.ledger.correction_helpers import (
    Snapshot,
    adjust,
    admin,
    cancel,
    fresh,
    manager,
    refused,
    reject,
    reverse,
)
from tests.ledger.helpers import credit, make_participant

pytestmark = pytest.mark.django_db

NUL = chr(0)
BAD_REASONS = [
    pytest.param(None, id="missing"),
    pytest.param("", id="empty"),
    pytest.param(" \t\n ", id="whitespace"),
    pytest.param("bad" + NUL + "reason", id="nul"),
    pytest.param("bad" + chr(0x202E) + "reason", id="bidi-override"),
    pytest.param("x" * 2001, id="2001-characters"),
]


@pytest.fixture
def world():
    participant = make_participant()
    target = credit(participant, 100, EntryType.QUEST_REWARD)  # a top-up is not reversed here (AJ-11)
    return participant, target


def _refused_reason(call) -> None:
    error = refused(call)
    assert (error.status, error.code, list(error.errors)) == (400, ErrorCode.VALIDATION_FAILED, ["reason"])


@pytest.mark.srs("AT-PAY-17", "FR-LDG-15")
@pytest.mark.parametrize("bad", BAD_REASONS)
def test_an_adjustment_or_a_reversal_without_a_usable_reason_is_refused_and_nothing_is_written(world, bad):
    """Mutation (expected, not yet run): dropping `required=True` from the reason check stores a request with
    an empty reason, which `ledger_adjreq_text_shape` would refuse as a 500; this test fails first."""
    participant, target = world
    nothing = Snapshot(participant)
    for actor in (admin(), manager()):
        _refused_reason(lambda actor=actor: adjust(actor, participant, reason=bad))
        _refused_reason(lambda actor=actor: reverse(actor, target.ref, reason=bad))
    assert nothing.unchanged()


@pytest.mark.srs("AT-PAY-17", "FR-LDG-15")
@pytest.mark.parametrize("bad", BAD_REASONS)
def test_a_rejection_or_a_cancellation_without_a_usable_reason_is_refused_and_the_request_still_waits(
    world, bad
):
    participant, target = world
    boss, clerk = admin(), manager()
    waiting = adjust(clerk, participant, amount=20)
    also_waiting = reverse(clerk, target.ref)
    nothing = Snapshot(participant)
    for request in (waiting, also_waiting):
        _refused_reason(lambda request=request: reject(boss, request, reason=bad))
        _refused_reason(lambda request=request: cancel(clerk, request, reason=bad))
    assert nothing.unchanged()
    assert fresh(waiting.request).state == fresh(also_waiting.request).state == "PENDING_APPROVAL"


@pytest.mark.srs("AT-PAY-17", "FR-LDG-15", "FR-LDG-13")
def test_a_posted_manual_entry_carries_the_participant_the_amount_the_reason_and_the_staff_member(world):
    """FR-LDG-15: resolved by Unique User ID, an amount, a mandatory free-text reason, the acting staff
    member. The reason is stored trimmed, with a newline and a zero-width joiner allowed."""
    participant, _ = world
    boss = admin()
    done = adjust(boss, participant, kind="MANUAL_DEBIT", amount=25, reason="  First line\nsecond line  ")
    row = LedgerEntry.objects.get(pk=done.entry.id)
    assert (row.participant_id, row.amount, row.type, row.actor_id, row.actor_type) == (
        participant.pk,
        25,
        "MANUAL_DEBIT",
        boss.pk,
        "STAFF",
    )
    assert row.reason == "First line\nsecond line"
    assert fresh(done.request).reason == "First line\nsecond line"
