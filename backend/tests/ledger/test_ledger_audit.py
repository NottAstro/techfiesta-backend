"""One `coins.entry_written` audit row per new entry (4.4a plan section 9, LG-20; FR-AUD-1 "Coins", FR-AUD-4,
AT-AUD-03 infrastructure; SD-88): in the same transaction, with the same correlation id, no personal
value, none
on a replay."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.ledger.models import LedgerEntry
from apps.ledger.sources import Source
from apps.ledger.types import EntryType, HoldKind
from tests.ledger.helpers import Actor, cid, credit, hold, make_participant, make_staff, posting

pytestmark = pytest.mark.django_db

METADATA_KEYS = {
    "transaction_id",
    "type",
    "amount",
    "balance_change",
    "balance_after",
    "held_after",
    "shortfall",
    "hold",
    "linked_transaction_id",
    "source_type",
    "source_id",
    "settings_version",
}


@pytest.mark.srs("FR-AUD-1", "FR-AUD-4", "AT-AUD-03", scope="infrastructure")
def test_each_new_entry_writes_one_audit_row_with_exact_metadata_and_no_personal_value():
    """Mutation (expected, not yet run): auditing a replay would give two rows for one entry."""
    a, staff = make_participant(), make_staff()
    correlation = cid()
    with posting([a], Actor.staff(staff.pk, roles={Role.COIN_MANAGER})) as session:
        entry = session.credit(
            participant=a.pk,
            type=EntryType.MANUAL_CREDIT,
            amount=25,
            source=Source("probe", "audit-1"),
            correlation_id=correlation,
            reason="Goodwill gesture",
        )
        session.credit(
            participant=a.pk,
            type=EntryType.MANUAL_CREDIT,
            amount=25,
            source=Source("probe", "audit-1"),
            correlation_id=correlation,
            reason="Goodwill gesture",
        )  # a replay
    (record,) = AuditLog.objects.filter(action="coins.entry_written", participant=a)
    assert (record.module, record.target_type, record.target_id) == ("coins", "ledger_entry", entry.ref)
    assert (record.actor_id, record.actor_role) == (staff.pk, "COIN_MANAGER")
    assert (record.correlation_id, record.reason) == (correlation, "Goodwill gesture")
    assert set(record.metadata) == METADATA_KEYS
    assert record.metadata["transaction_id"] == entry.ref and record.metadata["balance_after"] == 25
    assert record.metadata["settings_version"] == 1 and record.metadata["hold"] == ""
    everything = " ".join(
        str(getattr(record, column.name))
        for column in AuditLog._meta.concrete_fields
        if column.name != "metadata"
    ) + str(record.metadata)
    for personal in (a.email, a.full_name, a.unique_user_id, staff.email):
        assert personal not in everything


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_a_hold_and_its_resolution_are_audited_with_the_hold_reference_and_the_link():
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 30, HoldKind.REDEMPTION)
    with posting([a]) as session:
        released = session.release(hold_id=placed.id, correlation_id=cid())
    hold_record = AuditLog.objects.get(
        action="coins.entry_written", target_id=LedgerEntry.objects.get(pk=placed.hold_entry_id).ref
    )
    release_record = AuditLog.objects.get(action="coins.entry_written", target_id=released.ref)
    assert hold_record.metadata["hold"] == placed.ref == release_record.metadata["hold"]
    assert release_record.metadata["linked_transaction_id"] == hold_record.metadata["transaction_id"]
    assert release_record.actor_role == "SYSTEM"
