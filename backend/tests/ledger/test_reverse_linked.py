# ruff: noqa: E501  (long lines in docstrings and test data)
"""`corrections.reverse_linked`, the one business reversal (slice 4.6d1 CP-1; plan 4.6d RL-6; 4.6f RF-9, RF-13).

FR-REG-36 (2) and FR-REG-43 reverse an entry for a business reason that is not itself a coin request. The
function runs inside the caller's ledger session, inserts an APPLIED `ReversalRequest` (the FR-ANL-11 record)
and posts the REVERSAL through `session.reverse`, clamped to the available balance with the rest recorded as a
shortfall (LG-14, FR-REG-37, FR-LDG-10). An open request is answered BEFORE the insert: an APPLIED one is a
replay, a waiting one is `ReversalPending`, so `ledger_revreq_one_open` never surfaces as a 500."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.ledger import corrections, sources, verify
from apps.ledger.corrections import Authority, ReversalPending
from apps.ledger.errors import LedgerMisuse
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType, HoldKind, RequestState
from tests.ledger.correction_helpers import admin, approve, manager, reject, reverse
from tests.ledger.helpers import (
    Actor,
    cid,
    credit,
    hold,
    make_participant,
    posting,
    src,
    state_of,
)

pytestmark = pytest.mark.django_db

REWARD = EntryType.REGISTRATION_REWARD


def _linked(
    who, participant, entry, *, key="reg-cancel-RG-ABCDEFGH", reason="Registration cancelled.", **over
):
    """One `reverse_linked` in its own ledger session, the shape a caller uses: staff actor first."""
    with posting([participant], Actor.staff(who.pk, roles={Role.ADMIN})) as session:
        return corrections.reverse_linked(
            session=session,
            target_entry_id=entry.id,
            authority=over.pop("authority", Authority.admin(who.pk)),
            reason=reason,
            request_key=key,
            correlation_id=cid(),
        )


@pytest.fixture
def world():
    a, who = make_participant(), admin()
    return a, who, credit(a, 50, REWARD)


@pytest.mark.srs("FR-REG-36", "FR-REG-37", "FR-LDG-10", scope="infrastructure")
def test_a_reward_is_reversed_through_an_applied_request_and_the_balance_is_zero(world):
    a, who, reward = world
    done = _linked(who, a, reward)
    assert (done.amount, done.recovered, done.shortfall, done.already_reversed) == (50, 50, 0, False)
    request = ReversalRequest.objects.get()
    assert request.ref == done.reversal_id and request.ref.startswith("RV-")
    assert (request.state, request.approval_required, request.requested_role) == (
        RequestState.APPLIED.value,
        False,
        "ADMIN",
    )
    assert request.requested_by_id == who.pk and request.decided_by_id is None
    assert request.request_key == "reg-cancel-RG-ABCDEFGH" and request.target_entry_id == reward.id
    entry = LedgerEntry.objects.get(pk=request.applied_entry_id)
    assert (entry.type, entry.direction, entry.linked_entry_id, entry.amount) == (
        "REVERSAL",
        "DEBIT",
        reward.id,
        50,
    )
    assert entry.ref == done.entry_ref and state_of(a)[:2] == (0, 0)
    assert verify.problems(strict_corrections=True) == []  # M-3: the REVERSAL is one APPLIED request's entry


@pytest.mark.srs("FR-REG-37", "FR-LDG-10", "AT-REG-19", scope="infrastructure")
def test_a_spent_reward_recovers_what_is_left_and_records_the_shortfall_never_a_negative_balance(world):
    a, who, reward = world
    with posting([a]) as session:
        session.debit(
            participant=a.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=30,
            source=src(),
            correlation_id=cid(),
        )
    done = _linked(who, a, reward)
    assert (done.amount, done.recovered, done.shortfall) == (50, 20, 30)
    assert state_of(a)[:2] == (0, 0)
    assert LedgerEntry.objects.get(ref=done.entry_ref).shortfall == 30
    assert verify.problems(strict_corrections=True) == []


def test_coins_under_hold_are_never_touched(world):
    a, who, _ = world
    reward = credit(a, 50, REWARD)  # 100 in all
    placed = hold(a, 40, HoldKind.REDEMPTION)
    done = _linked(who, a, reward)
    assert (done.recovered, done.shortfall) == (50, 0)
    assert state_of(a)[:2] == (50, 40)  # the 40 under hold stay; 10 remain available
    assert placed.id and verify.problems(strict_corrections=True) == []


def test_the_request_is_audited_with_its_reason_and_a_linked_cause(world):
    a, who, reward = world
    done = _linked(who, a, reward, reason="Disqualified for plagiarism.")
    row = AuditLog.objects.get(action="coins.reversal_requested")
    assert (
        row.actor_id == who.pk and row.participant_id == a.pk and row.reason == "Disqualified for plagiarism."
    )
    assert row.target_id == done.reversal_id and row.new_status == "APPLIED"
    assert row.metadata["cause"] == "linked_reversal" and row.metadata["link"] == "reg-cancel-RG-ABCDEFGH"
    assert row.metadata["shortfall"] == 0 and row.metadata["transaction_id"] == done.entry_ref


@pytest.mark.srs("FR-REG-36", scope="infrastructure")
def test_a_second_call_is_a_replay_and_writes_nothing(world):
    a, who, reward = world
    first = _linked(who, a, reward)
    entries, audits = LedgerEntry.objects.count(), AuditLog.objects.count()
    second = _linked(who, a, reward)
    assert second.already_reversed is True and second.reversal_id == first.reversal_id
    assert (second.amount, second.recovered, second.shortfall, second.entry_ref) == (
        first.amount,
        first.recovered,
        first.shortfall,
        first.entry_ref,
    )
    assert (LedgerEntry.objects.count(), AuditLog.objects.count()) == (entries, audits)
    assert ReversalRequest.objects.count() == 1


def test_a_replay_under_another_key_still_answers_with_the_existing_request(world):
    a, who, reward = world
    first = _linked(who, a, reward, key="reg-cancel-RG-ABCDEFGH")
    again = _linked(who, a, reward, key="a-different-key-1")
    assert again.already_reversed is True and again.reversal_id == first.reversal_id
    assert ReversalRequest.objects.count() == 1


def test_an_admins_own_correction_through_the_coin_screen_is_a_replay_not_an_error(world):
    a, who, reward = world
    outcome = reverse(who, reward.ref)  # an Admin's request applies at once (4.4b)
    done = _linked(who, a, reward)
    assert done.already_reversed is True and done.reversal_id == outcome.request.ref
    assert ReversalRequest.objects.count() == 1 and LedgerEntry.objects.filter(type="REVERSAL").count() == 1


@pytest.mark.srs("FR-REG-36", scope="infrastructure")
def test_a_coin_managers_waiting_request_raises_reversal_pending_and_nothing_is_written(world):
    a, who, reward = world
    waiting = reverse(manager(), reward.ref).request
    assert waiting.state == "PENDING_APPROVAL"
    entries, audits = LedgerEntry.objects.count(), AuditLog.objects.count()
    with pytest.raises(ReversalPending) as pending:
        _linked(who, a, reward)
    assert pending.value.request_ref == waiting.ref
    assert (LedgerEntry.objects.count(), AuditLog.objects.count(), ReversalRequest.objects.count()) == (
        entries,
        audits,
        1,
    )
    assert state_of(a)[:2] == (50, 0)


def test_once_the_waiting_request_is_rejected_the_reversal_goes_ahead(world):
    a, who, reward = world
    waiting = reverse(manager(), reward.ref).request
    reject(who, waiting)
    done = _linked(who, a, reward)
    assert done.already_reversed is False and state_of(a)[:2] == (0, 0)
    assert ReversalRequest.objects.count() == 2  # the rejected one stays as the record


def test_once_the_waiting_request_is_approved_the_call_is_a_replay(world):
    a, who, reward = world
    waiting = reverse(manager(), reward.ref).request
    approve(who, waiting)
    done = _linked(who, a, reward)
    assert done.already_reversed is True and done.reversal_id == waiting.ref


def test_a_top_up_credit_is_never_reversed_here_it_is_a_409():
    a, who = make_participant(), admin()
    entry = credit(a, 10, EntryType.TOPUP_CREDIT)
    with pytest.raises(ApiError) as refused:
        _linked(who, a, entry)
    assert refused.value.status == 409 and "A top-up is reversed" in refused.value.errors["transaction_id"]
    assert ReversalRequest.objects.count() == 0


def test_a_reversal_cannot_be_reversed(world):
    a, who, reward = world
    done = _linked(who, a, reward)
    reversal = LedgerEntry.objects.get(ref=done.entry_ref)
    with pytest.raises(ApiError) as refused:
        _linked(who, a, reversal, key="reg-cancel-RG-ZZZZZZZZ")
    assert refused.value.status == 409


# --- Misuse is loud and writes nothing -------------------------------------------------------------------------


def test_the_sessions_actor_must_be_the_authoritys_admin(world):
    a, who, reward = world
    other = admin()
    with pytest.raises(LedgerMisuse):
        _linked(who, a, reward, authority=Authority.admin(other.pk))
    with posting([a]) as session, pytest.raises(LedgerMisuse):  # a SYSTEM session has no staff actor
        corrections.reverse_linked(
            session=session,
            target_entry_id=reward.id,
            authority=Authority.admin(who.pk),
            reason="Registration cancelled.",
            request_key="reg-cancel-RG-ABCDEFGH",
            correlation_id=cid(),
        )
    assert ReversalRequest.objects.count() == 0


def test_a_system_authority_inserts_and_replays_a_system_reversal_request(world):
    a, _who, reward = world
    with posting([a], Actor.system()) as session:
        first = corrections.reverse_linked(
            session=session,
            target_entry_id=reward.id,
            authority=Authority.system(),
            reason="Team voided at roster lock.",
            request_key="roster-lock-RG-ABCDEFGH",
            correlation_id=cid(),
        )
        second = corrections.reverse_linked(
            session=session,
            target_entry_id=reward.id,
            authority=Authority.system(),
            reason="Team voided at roster lock.",
            request_key="roster-lock-RG-ABCDEFGH",
            correlation_id=cid(),
        )
    assert first.already_reversed is False and second.already_reversed is True
    assert first.reversal_id == second.reversal_id
    req = ReversalRequest.objects.get()
    assert (req.requested_by_id, req.requested_role, req.approval_required, req.state, req.decided_by_id) == (
        None,
        "SYSTEM",
        False,
        RequestState.APPLIED.value,
        None,
    )
    assert LedgerEntry.objects.filter(type="REVERSAL").count() == 1


@pytest.mark.parametrize("key", ["reg-cancel:RG-ABCDEFGH", "short", "x" * 65, "has space key", "", None])
def test_a_request_key_the_table_would_refuse_is_misuse_not_a_500(world, key):
    a, who, reward = world
    with pytest.raises(LedgerMisuse):
        _linked(who, a, reward, key=key)
    assert ReversalRequest.objects.count() == 0


def test_a_target_of_a_participant_outside_the_session_is_misuse(world):
    _, who, reward = world
    stranger = make_participant()
    with posting([stranger], Actor.staff(who.pk, roles={Role.ADMIN})) as session, pytest.raises(LedgerMisuse):
        corrections.reverse_linked(
            session=session,
            target_entry_id=reward.id,
            authority=Authority.admin(who.pk),
            reason="Registration cancelled.",
            request_key="reg-cancel-RG-ABCDEFGH",
            correlation_id=cid(),
        )


def test_a_blank_reason_is_refused(world):
    a, who, reward = world
    with pytest.raises(ApiError) as refused:
        _linked(who, a, reward, reason="   ")
    assert refused.value.status == 400 and "reason" in refused.value.errors


def test_the_reused_key_for_another_entry_is_misuse(world):
    a, who, reward = world
    _linked(who, a, reward, key="the-same-key-001")
    other = credit(a, 20, REWARD)
    with pytest.raises(LedgerMisuse, match="request key"):
        _linked(who, a, other, key="the-same-key-001")
    assert ReversalRequest.objects.count() == 1


# --- RF-13, the posting guard after SETTLED ----------------------------------------------------------------------


@pytest.fixture
def resolver():
    """A resolver for the test-only `probe` source, as 4.6f registers for `registration` (RG -> event)."""
    mapping: dict[str, int] = {}
    sources.register_event_resolver("probe", lambda source_id: mapping.get(source_id))
    yield mapping
    sources.unregister_event_resolver("probe")


def _reward_of(event_id: int, mapping: dict[str, int]):
    a = make_participant()
    source = src()
    mapping[source.id] = event_id
    return a, credit(a, 50, REWARD, source)


@pytest.mark.srs("FR-REG-43", scope="infrastructure")
def test_a_settled_events_entry_is_refused_with_a_409_and_nothing_is_written(resolver):
    from tests.registrations.helpers import make_event

    event = make_event(state="SETTLED")
    a, reward = _reward_of(event.pk, resolver)
    who = admin()
    with pytest.raises(ApiError) as refused:
        _linked(who, a, reward)
    assert refused.value.status == 409
    assert refused.value.errors["event"] == "This event is settled. An Admin must reopen it first."
    assert ReversalRequest.objects.count() == 0 and state_of(a)[:2] == (50, 0)


def test_an_unsettled_events_entry_passes_the_guard_and_takes_the_event_row_for_share(resolver):
    from tests.registrations.helpers import make_event

    event = make_event(state="LIVE")
    a, reward = _reward_of(event.pk, resolver)
    done = _linked(admin(), a, reward)
    assert done.recovered == 50


def test_with_no_resolver_registered_the_guard_does_nothing():
    from tests.registrations.helpers import make_event

    event = make_event(state="SETTLED")
    a, who = make_participant(), admin()
    reward = credit(a, 50, REWARD)
    assert event.pk and _linked(who, a, reward).recovered == 50  # nothing resolves an event for `probe`


def test_a_source_with_no_event_is_not_guarded(resolver):
    a, who = make_participant(), admin()
    reward = credit(a, 50, REWARD)  # its source id is not in the mapping: the resolver answers None
    assert _linked(who, a, reward).recovered == 50


def test_a_resolver_can_only_be_registered_for_a_known_source_type():
    with pytest.raises(LedgerMisuse):
        sources.register_event_resolver("not_registered_type", lambda source_id: None)
