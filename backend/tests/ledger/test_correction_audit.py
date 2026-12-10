"""FR-RBAC-4 (held), FR-AUD-1 "Coins", AT-AUD-03 at infrastructure scope (4.4b plan 8; AJ-17; SD-88).

Every Coin Manager action writes exactly one audit row carrying the five facts (actor, participant, amount,
reason, time), with the exact metadata keys and no personal value. A replay writes none. One correlation id
spans an approval and the entry it wrote."""

from __future__ import annotations

import pytest

from apps.audit.models import AuditLog
from apps.ledger.types import EntryType
from tests.ledger.correction_helpers import adjust, admin, approve, cancel, manager, reject, reverse
from tests.ledger.helpers import credit, make_participant

pytestmark = pytest.mark.django_db

ADJUSTMENT_KEYS = {
    "request",
    "kind",
    "direction",
    "amount",
    "linked_transaction_id",
    "approval_required",
    "transaction_id",
}
REVERSAL_KEYS = {"request", "target_transaction_id", "amount", "transaction_id", "shortfall"}


@pytest.fixture
def world():
    participant = make_participant()
    credit(participant, 500)
    return participant, credit(participant, 40, EntryType.WINNER_REWARD)


def _one(action: str, participant) -> AuditLog:
    return AuditLog.objects.get(action=action, participant=participant)


def _text(record: AuditLog) -> str:
    columns = (str(getattr(record, c.name)) for c in AuditLog._meta.concrete_fields if c.name != "metadata")
    return " ".join(columns) + str(record.metadata)


def _no_personal_value(record: AuditLog, *accounts) -> None:
    text = _text(record)
    for account in accounts:
        for personal in (account.email, account.full_name, account.unique_user_id):
            assert personal is None or personal not in text


@pytest.mark.srs("FR-RBAC-4", "FR-AUD-1", "AT-AUD-03", scope="infrastructure")
def test_each_coin_manager_adjustment_action_writes_one_row_with_the_five_facts(world):
    """Mutation (expected, not yet run): a second `audit.record` on the same action fails `.get()` with
    MultipleObjectsReturned; dropping the amount from the metadata fails the key set."""
    participant, _ = world
    boss, clerk = admin(), manager()

    requested = adjust(clerk, participant, amount=60, reason="Prize correction")
    record = _one("coins.adjustment_requested", participant)
    assert (record.actor_id, record.actor_role, record.participant_id) == (
        clerk.pk,
        "COIN_MANAGER",
        participant.pk,
    )
    assert (record.reason, record.metadata["amount"], record.created_at is not None) == (
        "Prize correction",
        60,
        True,
    )
    assert (record.target_type, record.target_id, record.module) == (
        "coin_adjustment",
        requested.request.ref,
        "coins",
    )
    assert (record.previous_status, record.new_status) == ("", "PENDING_APPROVAL")
    assert set(record.metadata) == ADJUSTMENT_KEYS
    assert record.metadata["transaction_id"] == "" and record.metadata["approval_required"] is True
    _no_personal_value(record, participant, clerk)

    approved = approve(boss, requested, note="Checked")
    record = _one("coins.adjustment_approved", participant)
    assert (record.actor_id, record.actor_role, record.reason) == (boss.pk, "ADMIN", "Checked")
    assert set(record.metadata) == ADJUSTMENT_KEYS | {"requested_by_role"}
    assert (record.metadata["transaction_id"], record.metadata["requested_by_role"]) == (
        approved.entry.ref,
        "COIN_MANAGER",
    )
    written = AuditLog.objects.get(action="coins.entry_written", target_id=approved.entry.ref)
    assert written.correlation_id == record.correlation_id  # AT-AUD-03: one id spans the chain
    _no_personal_value(record, participant, boss)

    rejected = adjust(clerk, participant, amount=70, reason="Another")
    reject(boss, rejected, reason="Not justified")
    record = AuditLog.objects.get(action="coins.adjustment_rejected", participant=participant)
    assert (record.actor_id, record.reason, set(record.metadata)) == (
        boss.pk,
        "Not justified",
        ADJUSTMENT_KEYS,
    )

    cancelled = adjust(clerk, participant, amount=80, reason="Third")
    cancel(clerk, cancelled, reason="Withdrawn")
    record = AuditLog.objects.get(action="coins.adjustment_cancelled", participant=participant)
    assert (record.actor_id, record.actor_role, record.reason) == (clerk.pk, "COIN_MANAGER", "Withdrawn")
    assert (record.previous_status, record.new_status) == ("PENDING_APPROVAL", "CANCELLED")


@pytest.mark.srs("FR-RBAC-4", "FR-AUD-1", scope="infrastructure")
def test_each_reversal_action_writes_one_row_with_the_five_facts_and_the_shortfall(world):
    participant, target = world
    boss, clerk = admin(), manager()
    requested = reverse(clerk, target.ref, reason="Awarded twice")
    record = _one("coins.reversal_requested", participant)
    assert (record.actor_id, record.reason, record.metadata["amount"]) == (clerk.pk, "Awarded twice", 40)
    assert set(record.metadata) == REVERSAL_KEYS
    assert (record.metadata["target_transaction_id"], record.target_id) == (target.ref, requested.request.ref)
    assert record.target_type == "coin_reversal"

    approved = approve(boss, requested)
    record = _one("coins.reversal_approved", participant)
    assert set(record.metadata) == REVERSAL_KEYS | {"requested_by_role"}
    assert (record.metadata["transaction_id"], record.metadata["shortfall"]) == (approved.entry.ref, 0)
    assert AuditLog.objects.filter(action__startswith="coins.reversal_").count() == 2


@pytest.mark.srs("FR-RBAC-4", "FR-LDG-5", scope="infrastructure")
def test_an_admins_immediate_adjustment_writes_a_requested_row_and_an_entry_row_and_a_replay_writes_none(
    world,
):
    participant, _ = world
    boss = admin()
    first = adjust(boss, participant, amount=12, key="the-same-key-1")
    rows = AuditLog.objects.filter(participant=participant).count()
    record = _one("coins.adjustment_requested", participant)
    assert (record.previous_status, record.new_status, record.metadata["transaction_id"]) == (
        "",
        "APPLIED",
        first.entry.ref,
    )
    assert AuditLog.objects.filter(action="coins.entry_written", target_id=first.entry.ref).count() == 1

    again = adjust(boss, participant, amount=12, key="the-same-key-1")

    assert (again.replayed, again.request.pk) == (True, first.request.pk)
    assert AuditLog.objects.filter(participant=participant).count() == rows  # a replay writes nothing
