"""Account-state rules (SD-114 (4), review M-9): system payouts and staff corrections credit a SUSPENDED
participant; the participant's own earning and every spend raise `LedgerRefusal(ACCOUNT_NOT_ACTIVE)`,
which is not
an ApiError; a batch never fails as a whole because of one account."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, AccountState, Role
from apps.core.errors import ApiError
from apps.ledger import engine
from apps.ledger.errors import LedgerMisuse, LedgerRefusal, Refusal
from apps.ledger.types import TYPE_TABLE, EntryType, Group, HoldKind, Mode
from tests.ledger.helpers import (
    Actor,
    cid,
    credit,
    hold,
    make_participant,
    make_staff,
    posting,
    src,
    state_of,
)

pytestmark = pytest.mark.django_db


def _suspend(account):
    Account.objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)


@pytest.mark.srs("FR-LDG-12", "FR-LDG-1", scope="infrastructure")
def test_system_payouts_and_staff_corrections_credit_a_suspended_participant():
    """Mutation (expected, not yet run): requiring ACTIVE for every credit refuses the first posting."""
    a = make_participant()
    credit(a, 100)
    manager = Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})
    # Deliberate change (4.10 plan PR-14, review M-5): a PREDICTION_BONUS is posted by `bonus()` after a
    # PREDICTION hold's release, not by `credit()`. The hold below is placed and released while ACTIVE.
    placed = hold(a, 5, HoldKind.PREDICTION)
    with posting([a]) as session:
        session.release(hold_id=placed.id, correlation_id=cid())
    _suspend(a)
    with posting([a]) as session:  # SYSTEM payouts
        session.bonus(hold_id=placed.id, amount=5, correlation_id=cid())
        session.credit(
            participant=a.pk, type=EntryType.WINNER_REWARD, amount=7, source=src(), correlation_id=cid()
        )
    with posting([a], manager) as session:  # staff corrections
        session.credit(
            participant=a.pk,
            type=EntryType.MANUAL_CREDIT,
            amount=3,
            source=src(),
            correlation_id=cid(),
            reason="Goodwill",
        )
        session.debit(
            participant=a.pk,
            type=EntryType.MANUAL_DEBIT,
            amount=2,
            source=src(),
            correlation_id=cid(),
            reason="Correction",
        )
    assert state_of(a)[0] == 100 + 5 + 7 + 3 - 2


@pytest.mark.srs("FR-LDG-12", scope="infrastructure")
def test_the_participants_own_earning_and_every_spend_are_refused_while_suspended():
    a = make_participant()
    credit(a, 100)
    _suspend(a)
    attempts = {
        "own earning": lambda s: s.credit(
            participant=a.pk, type=EntryType.QUEST_REWARD, amount=1, source=src(), correlation_id=cid()
        ),
        "fee": lambda s: s.debit(
            participant=a.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=1,
            source=src(),
            correlation_id=cid(),
        ),
        "hold": lambda s: s.hold(
            participant=a.pk, kind=HoldKind.REDEMPTION, amount=1, source=src(), correlation_id=cid()
        ),
    }
    for name, attempt in attempts.items():
        actor = Actor.participant(a.pk) if name == "own earning" else Actor.system()
        with pytest.raises(LedgerRefusal) as refused, posting([a], actor) as session:
            attempt(session)
        assert refused.value.reason == Refusal.ACCOUNT_NOT_ACTIVE, name
        assert not isinstance(refused.value, ApiError)
    assert state_of(a) == (100, 0, 1)


@pytest.mark.srs("FR-LDG-12", scope="infrastructure")
def test_a_hold_placed_before_a_suspension_still_settles_and_releases():
    a = make_participant()
    credit(a, 100)
    to_settle, to_release = hold(a, 10, HoldKind.REDEMPTION), hold(a, 10, HoldKind.REDEMPTION)
    _suspend(a)
    with posting([a]) as session:
        session.settle(hold_id=to_settle.id, correlation_id=cid())
        session.release(hold_id=to_release.id, correlation_id=cid())
    assert state_of(a)[:2] == (90, 0)


@pytest.mark.srs("FR-LDG-12", scope="infrastructure")
def test_a_batch_never_fails_as_a_whole_because_of_one_account():
    """One `lock()` for three participants; the suspended one is refused and the others are paid, in one
    block."""
    good, suspended, also_good = make_participant(), make_participant(), make_participant()
    for account in (good, suspended, also_good):
        credit(account, 10)
    _suspend(suspended)
    refused = []
    with posting([good, suspended, also_good]) as session:
        for account in (good, suspended, also_good):
            try:
                session.hold(
                    participant=account.pk,
                    kind=HoldKind.REDEMPTION,
                    amount=4,
                    source=src(),
                    correlation_id=cid(),
                )
            except LedgerRefusal as refusal:
                refused.append((account.pk, refusal.reason))
    assert refused == [(suspended.pk, Refusal.ACCOUNT_NOT_ACTIVE)]
    assert [state_of(a)[1] for a in (good, suspended, also_good)] == [4, 0, 4]


@pytest.mark.srs("FR-LDG-12", scope="infrastructure")
def test_only_participant_accounts_hold_coins_and_a_participant_actor_may_only_post_for_itself():
    staff, a, b = make_staff(), make_participant(), make_participant()
    with pytest.raises(LedgerMisuse), posting([staff]):
        pass
    with pytest.raises(LedgerMisuse), posting([a, b], Actor.participant(a.pk)) as session:
        session.credit(
            participant=b.pk, type=EntryType.QUEST_REWARD, amount=1, source=src(), correlation_id=cid()
        )
    with pytest.raises(LedgerMisuse), posting([a], Actor.participant(a.pk)) as session:
        session.credit(
            participant=a.pk,
            type=EntryType.MANUAL_CREDIT,  # a participant cannot post a correction
            amount=1,
            source=src(),
            correlation_id=cid(),
            reason="Self service",
        )
    assert engine.Actor.system().kind == "SYSTEM"


# --- SD-115: the rule follows the entry type, not who posts it
# -------------------------------------------------

STATES = [
    AccountState.ACTIVE,
    AccountState.SUSPENDED,
    AccountState.PENDING_OTP,
    AccountState.PENDING_APPROVAL,
    AccountState.REJECTED,
]
GROUPED_MODES = (Mode.CREDIT, Mode.DEBIT, Mode.HOLD, Mode.ZERO)


def _post(session, participant, entry_type, spec):
    common = {"participant": participant, "amount": 5, "source": src(), "correlation_id": cid()}
    if spec.mode == Mode.CREDIT:
        return session.credit(type=entry_type, reason="Matrix", **common)
    if spec.mode == Mode.DEBIT:
        return session.debit(type=entry_type, reason="Matrix", **common)
    if spec.mode == Mode.ZERO:
        return session.note(type=entry_type, **common)
    kind = HoldKind.PREDICTION if entry_type == EntryType.PREDICTION_HOLD else HoldKind.REDEMPTION
    return session.hold(kind=kind, **common)


def _expected(spec, actor_kind, state):
    if actor_kind == "PARTICIPANT" and (
        spec.group == Group.CORRECTION
        or (spec.group == Group.OTHER and spec.mode in (Mode.CREDIT, Mode.ZERO))
    ):
        return LedgerMisuse
    if spec.group in (Group.OWN_EARN, Group.SPEND) and state != AccountState.ACTIVE:
        return LedgerRefusal
    return None


@pytest.mark.srs("FR-LDG-12", scope="infrastructure")
@pytest.mark.parametrize("actor_kind", ["PARTICIPANT", "STAFF", "SYSTEM"])
@pytest.mark.parametrize("state", STATES)
def test_every_type_by_state_and_actor_follows_sd_115(state, actor_kind):
    """SD-115. Mutation (expected, not yet run): keying the rule on the actor again lets a staff or SYSTEM
    QUEST_REWARD through for a SUSPENDED participant, or refuses a WINNER_REWARD."""
    staff = make_staff()
    for entry_type, spec in TYPE_TABLE.items():
        if spec.mode not in GROUPED_MODES:
            continue
        if spec.mode == Mode.CREDIT and spec.link_required:
            # Deliberate change (4.10 plan PR-14, review M-5): `credit()` refuses a link-required type, so
            # PREDICTION_BONUS has no `credit()` posting to judge here. Its state independence (SD-115, any
            # account state) is proven through `bonus()` in
            # `test_system_payouts_and_staff_corrections_credit_a_suspended_participant` and
            # `tests/ledger/test_prediction_bonus.py`.
            continue
        a = make_participant()
        credit(a, 1000)
        Account.objects.filter(pk=a.pk).update(state=state)
        actor = {
            "PARTICIPANT": Actor.participant(a.pk),
            "STAFF": Actor.staff(staff.pk, roles={Role.COIN_MANAGER}),
            "SYSTEM": Actor.system(),
        }[actor_kind]
        wanted = _expected(spec, actor_kind, state)
        before = state_of(a)
        if wanted is None:
            with posting([a], actor) as session:
                posted = _post(session, a.pk, entry_type, spec)
            # A hold posting returns the hold (its kind), every other posting the entry (its type).
            if spec.mode == Mode.HOLD:
                assert posted.kind == spec.hold_kind, (entry_type, state, actor_kind)
            else:
                assert posted.type == entry_type.value, (entry_type, state, actor_kind)
            assert state_of(a)[2] == before[2] + 1, (entry_type, state, actor_kind)
        else:
            with pytest.raises(wanted) as raised, posting([a], actor) as session:
                _post(session, a.pk, entry_type, spec)
            if wanted is LedgerRefusal:
                assert raised.value.reason == Refusal.ACCOUNT_NOT_ACTIVE, (entry_type, state, actor_kind)
            assert state_of(a) == before, (entry_type, state, actor_kind)


@pytest.mark.srs("FR-LDG-12", scope="infrastructure")
@pytest.mark.parametrize("state", STATES[1:])
def test_settlements_releases_and_corrections_apply_in_every_non_active_state(state):
    a = make_participant()
    credit(a, 100)
    to_settle, to_release = hold(a, 10, HoldKind.REDEMPTION), hold(a, 10, HoldKind.PREDICTION)
    Account.objects.filter(pk=a.pk).update(state=state)
    manager = Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})
    with posting([a], manager) as session:
        session.settle(hold_id=to_settle.id, correlation_id=cid())
        session.release(hold_id=to_release.id, correlation_id=cid())
        debit = session.debit(
            participant=a.pk,
            type=EntryType.MANUAL_DEBIT,
            amount=5,
            source=src(),
            correlation_id=cid(),
            reason="x",
        )
        session.reverse(entry_id=debit.id, correlation_id=cid(), reason="Undone")
    assert state_of(a)[:2] == (90, 0)
