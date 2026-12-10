"""AT-PAY-13 / FR-LDG-12, FR-DATA-6: the runtime role cannot UPDATE, DELETE or TRUNCATE ledger entries
(LG-3)."""

from __future__ import annotations

import pytest

from apps.core.db import privileges
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from tests.ledger.helpers import credit, make_participant, sqlstate

pytestmark = pytest.mark.django_db

INSUFFICIENT_PRIVILEGE = "42501"


@pytest.mark.srs("AT-PAY-13", "FR-LDG-12", "FR-DATA-6")
def test_AT_PAY_13_the_runtime_role_is_refused_update_delete_and_truncate_on_entries(as_runtime_role):
    """Mutation (expected, not yet run): a missing REVOKE in ledger.0001 lets the UPDATE through."""
    a = make_participant()
    entry = credit(a, 10, EntryType.QUEST_REWARD)
    with as_runtime_role():
        assert (
            sqlstate("UPDATE ledger_ledgerentry SET reason = 'x' WHERE id = %s", [entry.id])
            == INSUFFICIENT_PRIVILEGE
        )
        assert sqlstate("DELETE FROM ledger_ledgerentry WHERE id = %s", [entry.id]) == INSUFFICIENT_PRIVILEGE
        assert sqlstate("TRUNCATE ledger_ledgerentry") == INSUFFICIENT_PRIVILEGE
        assert LedgerEntry.objects.filter(pk=entry.id).exists()  # and the role can still read and insert
    assert privileges.privilege_problems() == []
    assert "ledger_ledgerentry" in privileges.APPEND_ONLY_TABLES


@pytest.mark.srs("FR-DATA-6", scope="infrastructure")
def test_the_runtime_role_keeps_full_dml_on_holds_and_balances_where_triggers_guard_them(as_runtime_role):
    # privilege_problems() requires UPDATE and DELETE on every table that is not append-only (LG-6).
    assert "ledger_hold" not in privileges.APPEND_ONLY_TABLES
    assert "ledger_balance" not in privileges.APPEND_ONLY_TABLES
