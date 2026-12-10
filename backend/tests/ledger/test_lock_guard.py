"""The single-lock guard and the lock order (4.4a plan 5.3; review H-1).

The guard is scoped to the atomic block: `lock()` refuses (LedgerMisuse) when this block, or an enclosing
one that
is still open, already holds a ledger lock, and allows sibling blocks (one eager Celery job posts for many
holds,
and the main suite posts many times in one transaction). `lock()` accepts accounts the caller already holds
`FOR UPDATE` at G1."""

from __future__ import annotations

import re

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Account
from apps.ledger import engine
from apps.ledger.errors import LedgerMisuse
from apps.ledger.types import EntryType
from tests.ledger.helpers import Actor, cid, credit, make_participant, posting, src

pytestmark = pytest.mark.django_db


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_a_second_lock_in_the_same_block_is_refused():
    a, b = make_participant(), make_participant()
    with transaction.atomic():
        engine.lock(participants=[a.pk], actor=Actor.system())
        with pytest.raises(LedgerMisuse):
            engine.lock(participants=[b.pk], actor=Actor.system())


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_a_nested_block_inside_a_block_that_holds_a_lock_is_refused_at_any_depth():
    """Mutation (expected, not yet run): scoping the guard to the transaction (as the draft did) trips the
    sibling test below; ignoring savepoint depth lets this nested call through."""
    a, b = make_participant(), make_participant()
    with transaction.atomic():
        engine.lock(participants=[a.pk], actor=Actor.system())
        with transaction.atomic(), transaction.atomic(), pytest.raises(LedgerMisuse):
            engine.lock(participants=[b.pk], actor=Actor.system())


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_sibling_blocks_in_one_transaction_each_take_their_own_lock():
    a, b = make_participant(), make_participant()
    for participant in (a, b, a, b, a):
        credit(participant, 1, EntryType.QUEST_REWARD)  # five `posting` blocks, one transaction
    with transaction.atomic():
        for participant in (a, b):  # a loop of nested sibling blocks under one outer block
            with transaction.atomic():
                engine.lock(participants=[participant.pk], actor=Actor.system())


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_a_session_works_in_a_nested_block_of_the_block_that_locked():
    a = make_participant()
    with posting([a]) as session, transaction.atomic():
        entry = session.credit(
            participant=a.pk, type=EntryType.QUEST_REWARD, amount=3, source=src(), correlation_id=cid()
        )
    assert entry.balance_after == 3


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_accounts_the_caller_already_holds_for_update_are_accepted_and_not_locked_again():
    """The referral reward during signup. Mutation (expected, not yet run): ignoring `held_for_update`
    issues a
    second FOR KEY SHARE on the account."""
    a, b = make_participant(), make_participant()
    with transaction.atomic():
        Account.objects.select_for_update().get(pk=a.pk)  # G1 FOR UPDATE, as the signup transaction holds it
        with CaptureQueriesContext(connection) as captured:
            session = engine.lock(participants=[a.pk, b.pk], actor=Actor.system(), held_for_update=[a.pk])
    key_share = [q["sql"] for q in captured.captured_queries if "FOR KEY SHARE" in q["sql"]]
    assert session is not None and len(key_share) == 1 and f"id = {b.pk} " in key_share[0]


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_locks_are_taken_in_ascending_order_whatever_the_argument_order():
    """G1 (accounts, ascending id) before G3 (balance rows, ascending participant id)."""
    first, second, third = make_participant(), make_participant(), make_participant()
    with transaction.atomic(), CaptureQueriesContext(connection) as captured:
        engine.lock(participants=[third.pk, first.pk, second.pk], actor=Actor.system())
    statements = [q["sql"] for q in captured.captured_queries]
    accounts = [
        int(m.group(1)) for s in statements if (m := re.search(r"accounts_account WHERE id = (\d+) FOR", s))
    ]
    # a new participant's row is selected, inserted and selected again, so each id shows up more than once
    balances = [
        int(m.group(1))
        for s in statements
        if (m := re.search(r"ledger_balance WHERE participant_id = (\d+) FOR NO KEY UPDATE", s))
    ]
    assert accounts == sorted(accounts) == [first.pk, second.pk, third.pk]
    assert list(dict.fromkeys(balances)) == [first.pk, second.pk, third.pk]  # first appearances, ascending
    last_account = max(i for i, s in enumerate(statements) if "accounts_account WHERE id" in s)
    first_balance = min(i for i, s in enumerate(statements) if "ledger_balance WHERE" in s)
    assert last_account < first_balance


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_sibling_blocks_without_a_savepoint_are_refused_with_advice_on_how_to_fix_the_call():
    """Review L-4, TD-53. Two `atomic(savepoint=False)` blocks share a path and cannot be told apart, so the
    second `lock()` is refused loudly. Mutation (expected, not yet run): a message without the advice
    fails."""
    a, b = make_participant(), make_participant()
    with transaction.atomic():
        with transaction.atomic(savepoint=False):
            engine.lock(participants=[a.pk], actor=Actor.system())
        with transaction.atomic(savepoint=False), pytest.raises(LedgerMisuse) as refused:
            engine.lock(participants=[b.pk], actor=Actor.system())
    assert "own atomic() block with a savepoint (the default), not atomic(savepoint=False)" in str(
        refused.value
    )


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_sibling_blocks_may_lock_in_descending_order_and_only_an_outermost_run_retries():
    """Documented, not refused (`locks.py`, review L-4): ascending order holds within one `lock()` call;
    across
    siblings of one outer transaction a deadlock is possible and is retried only by an outermost
    `engine.run()`,
    which runs its function once when nested (here, inside the test's transaction)."""
    low, high = make_participant(), make_participant()
    credit(high, 1, EntryType.QUEST_REWARD)
    credit(low, 1, EntryType.QUEST_REWARD)  # a lower id after a higher one, in sibling blocks: accepted
    calls = []

    def once():
        calls.append(1)
        return credit(low, 1, EntryType.QUEST_REWARD).balance_after

    assert engine.run(once) == 2 and len(calls) == 1
