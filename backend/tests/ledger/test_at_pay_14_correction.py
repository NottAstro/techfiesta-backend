"""AT-PAY-14, FR-LDG-13, FR-LDG-14, SD-116 (4.4b plan 11; AJ-2, AJ-14; review L-2).

An approved reversal and an applied ADJUSTMENT each append an entry linked to the original, with the reason.
The original stays byte-identical and visible: the participant's history (4.4a route) and the staff history
both show it beside its correction, with `reversed_by` set. A participant sees a correction's own staff reason
(SD-116) and never a rejection or cancellation note; staff rows carry public references only."""

from __future__ import annotations

import pytest

from apps.core.errors import ErrorCode
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from tests.festival.fest_helpers import client_for
from tests.ledger.correction_helpers import adjust, admin, approve, manager, refused, reject, reverse
from tests.ledger.helpers import credit, make_participant

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

STAFF_HISTORY_KEYS = {
    "transaction_id",
    "type",
    "effect",
    "direction",
    "amount",
    "balance_change",
    "balance_after",
    "held_after",
    "available_after",
    "shortfall",
    "linked_transaction_id",
    "reason",
    "actor",
    "source_type",
    "correlation_id",
    "hold",
    "reversed_by",
    "request",
    "created_at",
}


def _row(entry) -> dict:
    return LedgerEntry.objects.filter(pk=entry.id).values().get()


@pytest.fixture
def world():
    participant = make_participant()
    credit(participant, 100)
    mistaken = credit(participant, 40, EntryType.QUEST_REWARD)  # entered twice
    wrong = credit(participant, 30, EntryType.QUEST_REWARD)  # the amount was wrong
    return participant, mistaken, wrong


@pytest.mark.srs("AT-PAY-14", "FR-LDG-13", "FR-LDG-14")
def test_a_reversal_and_a_linked_adjustment_are_new_entries_and_the_originals_never_change(world):
    """Mutation (expected, not yet run): updating or deleting an original entry in the workflow fails the
    byte-identical comparison (and the append-only trigger refuses it first)."""
    participant, mistaken, wrong = world
    boss = admin()
    originals = (_row(mistaken), _row(wrong))

    reversal = approve(boss, reverse(manager(), mistaken.ref, reason="Entered twice"))
    fix = adjust(
        boss,
        participant,
        kind="ADJUSTMENT",
        direction="DEBIT",
        amount=10,
        linked=wrong.ref,
        reason="The amount was 20, not 30",
    )

    assert fix.status == 201
    reversal_row = LedgerEntry.objects.get(pk=reversal.entry.id)
    fix_row = LedgerEntry.objects.get(pk=fix.entry.id)
    assert (reversal_row.type, reversal_row.reason, reversal_row.linked_entry_id) == (
        "REVERSAL",
        "Entered twice",
        mistaken.id,
    )
    assert (fix_row.type, fix_row.direction, fix_row.reason, fix_row.linked_entry_id) == (
        "ADJUSTMENT",
        "DEBIT",
        "The amount was 20, not 30",
        wrong.id,
    )
    assert (_row(mistaken), _row(wrong)) == originals


@pytest.mark.srs("AT-PAY-14", "FR-LDG-14", "FR-API-25")
def test_the_participants_history_shows_each_original_beside_its_correction_and_its_reason(world):
    participant, mistaken, wrong = world
    boss = admin()
    reversal = approve(boss, reverse(manager(), mistaken.ref, reason="Entered twice"))
    fix = adjust(
        boss,
        participant,
        kind="ADJUSTMENT",
        direction="DEBIT",
        amount=10,
        linked=wrong.ref,
        reason="Too high",
    )

    rows = {
        row["transaction_id"]: row
        for row in client_for(participant).get("/api/coins/history?page_size=200").json()["results"]
    }

    assert {mistaken.ref, wrong.ref, reversal.entry.ref, fix.entry.ref} <= set(
        rows
    )  # originals still visible
    assert rows[reversal.entry.ref]["linked_transaction_id"] == mistaken.ref
    assert rows[fix.entry.ref]["linked_transaction_id"] == wrong.ref
    # SD-116: a correction shows its own staff reason; every other row shows none.
    assert (
        rows[reversal.entry.ref]["reason"] == "Entered twice" and rows[fix.entry.ref]["reason"] == "Too high"
    )
    assert rows[mistaken.ref]["reason"] is None and rows[wrong.ref]["reason"] is None


@pytest.mark.srs("AT-PAY-14", "FR-LDG-14", "FR-RBAC-4", scope="infrastructure")
def test_the_staff_history_shows_reversed_by_the_request_and_public_references_only(world):
    participant, mistaken, wrong = world
    boss = admin()
    request = reverse(manager(), mistaken.ref, reason="Entered twice")
    reversal = approve(boss, request)

    response = client_for(manager()).get(
        f"/api/admin/coins/participants/{participant.unique_user_id}/history"
    )
    assert response.status_code == 200
    rows = {row["transaction_id"]: row for row in response.json()["results"]}

    assert all(set(row) == STAFF_HISTORY_KEYS for row in rows.values())  # exact keys: no key, no source id
    assert rows[mistaken.ref]["reversed_by"] == reversal.entry.ref
    assert rows[reversal.entry.ref]["request"] == request.request.ref
    assert rows[reversal.entry.ref]["actor"] == {"type": "STAFF", "name": boss.full_name}
    assert rows[wrong.ref]["reversed_by"] is None and rows[wrong.ref]["request"] is None
    text = response.content.decode()
    for hidden in ("idempotency", "REVERSAL:entry", "source_id", "threshold"):
        assert hidden not in text


@pytest.mark.srs("AT-PAY-14", "FR-LDG-14")
def test_a_reversed_entry_cannot_be_reversed_again_and_a_reversal_cannot_be_reversed(world):
    """AJ-11, review L-3: a second reversal of an entry is a refusal here, never the replay `reverse()`
    would give."""
    participant, mistaken, _ = world
    boss = admin()
    done = reverse(boss, mistaken.ref)
    for target in (mistaken, done.entry):
        error = refused(lambda target=target: reverse(boss, target.ref))
        assert (error.status, error.code, list(error.errors)) == (
            409,
            ErrorCode.VALIDATION_FAILED,
            ["transaction_id"],
        )
    assert (
        client_for(manager()).get(f"/api/admin/coins/entries/{mistaken.ref}").json()["not_reversible_because"]
        == "ALREADY_REVERSED"
    )


@pytest.mark.srs("AT-PAY-14", "FR-LDG-16", "FR-LDG-13")
def test_a_participant_never_sees_a_rejection_note_or_an_approval_note(world):
    """SD-116: only the entry's own reason is shown; the decision notes live on the request rows."""
    participant, mistaken, wrong = world
    boss, clerk = admin(), manager()
    refused_request = adjust(clerk, participant, amount=500, reason="Unposted reason zp55")
    reject(boss, refused_request, reason="Rejection note kz93: the prize was never awarded")
    accepted = adjust(clerk, participant, amount=60, reason="Prize correction two")
    approve(boss, accepted, note="Approval note qx41: checked with the desk")

    body = client_for(participant).get("/api/coins/history?page_size=200").content.decode()

    assert "Rejection note kz93" not in body and "Approval note qx41" not in body
    assert "Unposted reason zp55" not in body  # a rejected request never posted, so its reason is nowhere
    assert (
        "Prize correction two" in body and "Prize correction" in body
    )  # the entry's own reason, once posted
    staff = client_for(clerk).get("/api/admin/coins/adjustments?state=REJECTED").json()["results"]
    assert [row["decision_reason"] for row in staff] == ["Rejection note kz93: the prize was never awarded"]
