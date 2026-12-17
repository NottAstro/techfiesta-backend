"""AT-RBAC-14 / FR-RBAC-13 (the ledger half): no role, the owner included, can change or delete a ledger
entry.

Two layers (LG-3): the runtime role has no privilege (42501), and a trigger refuses for every role (23001,
restrict_violation). Holds change once and are never deleted; balances never go back and are never deleted."""

from __future__ import annotations

import pytest
from django.db import connection
from django.urls import resolve, reverse

from apps.ledger.types import EntryType, HoldKind
from tests.ledger.helpers import all_immediate, credit, hold, make_participant, sqlstate

pytestmark = pytest.mark.django_db

INSUFFICIENT_PRIVILEGE = "42501"
RESTRICT_VIOLATION = "23001"


@pytest.mark.srs("AT-RBAC-14", "FR-RBAC-13")
def test_AT_RBAC_14_the_runtime_role_is_refused_with_insufficient_privilege(as_runtime_role):
    """The runtime role's refusal is a 42501 'privilege' error, as AT-RBAC-15 asserts for the audit log."""
    a = make_participant()
    entry = credit(a, 10, EntryType.QUEST_REWARD)
    with as_runtime_role():
        assert (
            sqlstate("UPDATE ledger_ledgerentry SET reason = 'x' WHERE id = %s", [entry.id])
            == INSUFFICIENT_PRIVILEGE
        )
        assert sqlstate("DELETE FROM ledger_ledgerentry WHERE id = %s", [entry.id]) == INSUFFICIENT_PRIVILEGE


@pytest.mark.srs("AT-RBAC-14", "FR-RBAC-13")
def test_AT_RBAC_14_even_the_owner_role_cannot_update_delete_or_truncate_an_entry():
    """Mutation (expected, not yet run): dropping trigger ledger_entry_append_only lets the owner UPDATE."""
    a = make_participant()
    entry = credit(a, 10, EntryType.QUEST_REWARD)
    assert (
        sqlstate("UPDATE ledger_ledgerentry SET reason = 'x' WHERE id = %s", [entry.id]) == RESTRICT_VIOLATION
    )
    assert sqlstate("DELETE FROM ledger_ledgerentry WHERE id = %s", [entry.id]) == RESTRICT_VIOLATION
    all_immediate()  # TRUNCATE refuses (55006) while a deferred foreign-key check is pending
    # Entries are referenced by holds and balances, so PostgreSQL refuses a lone TRUNCATE (0A000) before any
    # trigger; naming the whole referencing group reaches the statement trigger.
    # The hold and balance triggers raise the same 23001, so they are disabled here (owner role, rolled
    # back with
    # the test): only `ledger_entry_no_truncate` can be the one that refuses. Mutation (expected, not yet
    # run):
    # dropping that trigger makes this TRUNCATE succeed.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_trigger WHERE tgname = 'ledger_entry_no_truncate'"
            " AND tgrelid = 'ledger_ledgerentry'::regclass AND NOT tgisinternal"
        )
        assert cursor.fetchone()[0] == 1
        cursor.execute("ALTER TABLE ledger_hold DISABLE TRIGGER ledger_hold_no_truncate")
        cursor.execute("ALTER TABLE ledger_balance DISABLE TRIGGER ledger_balance_no_truncate")
        # Deliberate change (4.4b): the two request tables reference entries, so they join the group and their
        # statement triggers are disabled too.
        cursor.execute("ALTER TABLE ledger_adjustmentrequest DISABLE TRIGGER ledger_request_no_truncate")
        cursor.execute("ALTER TABLE ledger_reversalrequest DISABLE TRIGGER ledger_request_no_truncate")
        # Deliberate change (4.12a): a redemption references entries and holds, and a stock movement
        # references a redemption, so both join the group and their statement triggers are disabled too.
        cursor.execute("ALTER TABLE redemption_redemption DISABLE TRIGGER redemption_redemption_no_truncate")
        cursor.execute(
            "ALTER TABLE redemption_stockmovement DISABLE TRIGGER redemption_stockmovement_no_truncate"
        )
        # Deliberate change (4.10 plan, review M-5): `predictions_stake` references entries and holds, so it
        # joins the group and its statement trigger is disabled too.
        cursor.execute("ALTER TABLE predictions_stake DISABLE TRIGGER predictions_stake_no_truncate")
        # Deliberate change (4.11a plan section 13.3): a top-up references entries (its pending and credit
        # entry) and its payment link references the top-up, so both join the group and their statement
        # triggers are disabled too.
        cursor.execute("ALTER TABLE topups_topup DISABLE TRIGGER topups_topup_no_truncate")
        cursor.execute("ALTER TABLE topups_topuppayment DISABLE TRIGGER topups_topuppayment_no_truncate")
        # Deliberate change (4.11b, ED-12): `ledger_holdexpirymark` references holds, so it joins the group.
        cursor.execute("ALTER TABLE ledger_holdexpirymark DISABLE TRIGGER ledger_holdmark_no_truncate")
        # Deliberate change (4.6f, RF-8): `results_finalisationaward` references entries.
        # Deliberate change (4.8c, C.2): `sidequest_attempt` and `sidequest_reversaldue` reference entries,
        # and the 4.8b/4.8c result-row and review tables reference attempts/flags, so they join the group
        # and their statement triggers are disabled too.
        cursor.execute("ALTER TABLE sidequest_attempt DISABLE TRIGGER sidequest_attempt_no_truncate")
        cursor.execute("ALTER TABLE sidequest_resultrow DISABLE TRIGGER sidequest_resultrow_no_truncate")
        cursor.execute("ALTER TABLE sidequest_proctorflag DISABLE TRIGGER sidequest_proctorflag_no_truncate")
        cursor.execute(
            "ALTER TABLE sidequest_flagresolution DISABLE TRIGGER sidequest_flagresolution_no_truncate"
        )
        cursor.execute("ALTER TABLE sidequest_reversaldue DISABLE TRIGGER sidequest_reversaldue_no_truncate")
        cursor.execute(
            "ALTER TABLE sidequest_firstcompletion DISABLE TRIGGER sidequest_firstcompletion_no_truncate"
        )
        cursor.execute("ALTER TABLE sidequest_attemptnote DISABLE TRIGGER sidequest_attemptnote_no_truncate")
        cursor.execute(
            "ALTER TABLE sidequest_reviewdecision DISABLE TRIGGER sidequest_reviewdecision_no_truncate"
        )
        # Deliberate change (4.8d, LB-08): `sidequest_boardstanding` references `reward_entry`.
        cursor.execute(
            "ALTER TABLE sidequest_boardstanding DISABLE TRIGGER sidequest_boardstanding_no_truncate"
        )
        # Deliberate change (4.9b, 4.9c): a challenge assignment references entries, and its evidence
        # references the assignment; a challenge trigger references an attempt. All three join the group.
        cursor.execute(
            "ALTER TABLE challenges_challengetrigger DISABLE TRIGGER challenges_challengetrigger_no_truncate"
        )
        cursor.execute(
            "ALTER TABLE challenges_challengeassignment DISABLE TRIGGER "
            "challenges_challengeassignment_no_truncate"
        )
        cursor.execute(
            "ALTER TABLE challenges_challengeevidence DISABLE TRIGGER "
            "challenges_challengeevidence_no_truncate"
        )
        # Deliberate change (4.14c): a rejection waiver references a reversal due, so it joins the group.
        cursor.execute(
            "ALTER TABLE sidequest_reversalrejectionwaiver DISABLE TRIGGER "
            "sidequest_reversalrejectionwaiver_no_truncate"
        )
        group = (
            "TRUNCATE ledger_ledgerentry, ledger_hold, ledger_balance,"
            " challenges_challengeassignment, challenges_challengeevidence, challenges_challengetrigger,"
            " ledger_adjustmentrequest, ledger_reversalrequest, ledger_holdexpirymark,"
            " redemption_redemption, redemption_stockmovement, predictions_stake,"
            " topups_topup, topups_topuppayment, results_finalisationaward,"
            " sidequest_attempt, sidequest_resultrow, sidequest_proctorflag,"
            " sidequest_flagresolution, sidequest_reversaldue, sidequest_firstcompletion,"
            " sidequest_attemptnote, sidequest_reviewdecision, sidequest_boardstanding,"
            " sidequest_reversalrejectionwaiver"
        )
    assert sqlstate(group) == RESTRICT_VIOLATION


@pytest.mark.srs("AT-RBAC-14", "FR-RBAC-13")
def test_AT_RBAC_14_holds_and_balances_are_never_deleted_or_truncated_even_by_the_owner():
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 10, HoldKind.REDEMPTION)
    assert sqlstate("DELETE FROM ledger_hold WHERE id = %s", [placed.id]) == RESTRICT_VIOLATION
    assert sqlstate("DELETE FROM ledger_balance WHERE participant_id = %s", [a.pk]) == RESTRICT_VIOLATION
    all_immediate()
    # Deliberate change (4.12a): a redemption references holds, so PostgreSQL refuses a lone TRUNCATE of
    # `ledger_hold` (0A000) before any trigger; the referencing group reaches the statement triggers.
    assert (
        sqlstate(
            "TRUNCATE ledger_hold, ledger_holdexpirymark, redemption_redemption, redemption_stockmovement,"
            " predictions_stake"
        )
        == RESTRICT_VIOLATION
    )
    assert sqlstate("TRUNCATE ledger_balance") == RESTRICT_VIOLATION


@pytest.mark.srs("AT-RBAC-14", "FR-RBAC-13")
@pytest.mark.parametrize("name", ["coins-balance", "coins-history"])
def test_AT_RBAC_14_no_ledger_route_accepts_a_change_or_a_delete(name):
    view_class = resolve(reverse(name)).func.cls
    assert {m for m in ("post", "put", "patch", "delete") if hasattr(view_class, m)} == set()
