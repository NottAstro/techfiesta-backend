# ruff: noqa: S608, S311  (fixed SQL text; seeded generators, not cryptography)
"""The ledger against a pure-Python model (4.4a plan section 12, LG-4; review M-8).

20 fixed seeds x 300 operations over 5 participants, drawn from credit, debit, hold, settle, release, reverse,
adjust, replay and refused operations. After every operation the database equals the model; the recompute is
clean (for the participant touched after each operation, for everyone every 50 operations); a refusal
leaves the
state unchanged. The whole run is the RUNTIME role, so an UPDATE or `SELECT ... FOR UPDATE` on an entry
anywhere in
the engine fails with 42501. No `hypothesis`: seeded generators (the plan's decision)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

import pytest

from apps.accounts.models import Role
from apps.ledger import verify
from apps.ledger.errors import LedgerRefusal, Refusal
from apps.ledger.models import Balance
from apps.ledger.types import Direction, EntryType, HoldKind
from tests.ledger.helpers import Actor, cid, make_participant, make_staff, posting, src

pytestmark = pytest.mark.django_db

# Deliberate change (4.10 plan PR-14, review M-5): PREDICTION_BONUS left the credit set, because a bonus needs
# a link and is posted by `Session.bonus()` after a PREDICTION hold's release; the model has a `bonus` step.
EARN = [
    EntryType.QUEST_REWARD,
    EntryType.CHALLENGE_REWARD,
    EntryType.WINNER_REWARD,
]
OPERATIONS = 300
PARTICIPANTS = 5


@dataclass
class Model:
    balance: dict = field(default_factory=dict)
    held: dict = field(default_factory=dict)
    holds: dict = field(default_factory=dict)  # hold id -> [participant, amount, state, kind]
    bonused: set = field(default_factory=set)  # hold ids that already carry their one PREDICTION_BONUS
    entries: list = field(default_factory=list)  # {id, participant, type, effect, reversed}

    def available(self, pid):
        return self.balance[pid] - self.held[pid]


def _check(model: Model, pids, touched):
    for pid in pids:
        row = Balance.objects.filter(pk=pid).values_list("balance", "held").first() or (0, 0)
        assert row == (model.balance[pid], model.held[pid]), pid
    assert verify.problems([touched]) == []


@pytest.mark.srs("AT-PAY-07", "FR-LDG-2", "FR-LDG-10", "FR-LDG-11", scope="infrastructure")
@pytest.mark.parametrize("seed", range(20))
def test_the_ledger_equals_the_model_after_every_operation(seed, as_runtime_role):
    """Mutation (expected, not yet run): computing available without `held` in the engine accepts a spend the
    model refuses (the states then differ) or hits `ledger_entry_balance_bounds`; an engine that refuses too
    eagerly fails the refusal assertion, which checks the attempted amount really exceeded the model's
    available
    balance."""
    rng = random.Random(seed)
    people = [make_participant() for _ in range(PARTICIPANTS)]
    pids = [p.pk for p in people]
    manager = Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})
    model = Model(balance=dict.fromkeys(pids, 0), held=dict.fromkeys(pids, 0))
    credits_done: list = []  # (participant, source, amount, type) for replays

    def record(entry, pid, effect):
        model.entries.append(
            {"id": entry.id, "participant": pid, "type": entry.type, "effect": effect, "reversed": False}
        )

    with as_runtime_role():
        for step in range(OPERATIONS):
            pid = rng.choice(pids)
            kind = rng.choice(
                [
                    "credit",
                    "credit",
                    "debit",
                    "hold",
                    "settle",
                    "release",
                    "bonus",
                    "reverse",
                    "adjust",
                    "replay",
                    "refused",
                ]
            )
            before = (dict(model.balance), dict(model.held))
            attempted = None  # the amount of a spend in flight: a refusal must be justified by it
            try:
                if kind == "credit":
                    amount, entry_type, source = rng.randint(1, 60), rng.choice(EARN), src()
                    with posting([pid]) as session:
                        entry = session.credit(
                            participant=pid,
                            type=entry_type,
                            amount=amount,
                            source=source,
                            correlation_id=cid(),
                        )
                    model.balance[pid] += amount
                    record(entry, pid, amount)
                    credits_done.append((pid, source, amount, entry_type))
                elif kind == "debit":
                    amount = attempted = rng.randint(1, 80)
                    with posting([pid]) as session:
                        entry = session.debit(
                            participant=pid,
                            type=EntryType.CHALLENGE_ACCEPT_FEE,
                            amount=amount,
                            source=src(),
                            correlation_id=cid(),
                        )
                    model.balance[pid] -= amount
                    record(entry, pid, -amount)
                elif kind == "hold":
                    amount, hold_kind = rng.randint(1, 80), rng.choice(list(HoldKind))
                    attempted = amount
                    with posting([pid]) as session:
                        placed = session.hold(
                            participant=pid, kind=hold_kind, amount=amount, source=src(), correlation_id=cid()
                        )
                    model.held[pid] += amount
                    model.holds[placed.id] = [pid, amount, "ACTIVE", hold_kind]
                elif kind in ("settle", "release"):
                    active = [
                        h
                        for h, (owner, _, state, _kind) in model.holds.items()
                        if owner == pid and state == "ACTIVE"
                    ]
                    if not active:
                        continue
                    hold_id = rng.choice(active)
                    amount = model.holds[hold_id][1]
                    with posting([pid]) as session:
                        entry = getattr(session, kind)(hold_id=hold_id, correlation_id=cid())
                    model.held[pid] -= amount
                    model.holds[hold_id][2] = "SETTLED" if kind == "settle" else "RELEASED"
                    if kind == "settle":
                        model.balance[pid] -= amount
                    record(entry, pid, -amount if kind == "settle" else 0)
                elif kind == "bonus":
                    ready = [
                        h
                        for h, (owner, _, state, hold_kind) in model.holds.items()
                        if owner == pid
                        and state == "RELEASED"
                        and hold_kind == HoldKind.PREDICTION
                        and h not in model.bonused
                    ]
                    if not ready:
                        continue
                    hold_id, amount = rng.choice(ready), rng.randint(1, 50)
                    with posting([pid]) as session:
                        entry = session.bonus(hold_id=hold_id, amount=amount, correlation_id=cid())
                    model.bonused.add(hold_id)
                    model.balance[pid] += amount
                    record(entry, pid, amount)
                elif kind == "reverse":
                    candidates = [
                        e
                        for e in model.entries
                        if e["participant"] == pid
                        and e["effect"] != 0
                        and not e["reversed"]
                        and e["type"] != "REVERSAL"
                    ]
                    if not candidates:
                        continue
                    target = rng.choice(candidates)
                    with posting([pid], manager) as session:
                        entry = session.reverse(
                            entry_id=target["id"], correlation_id=cid(), reason="Property test"
                        )
                    target["reversed"] = True
                    effect = (
                        -min(target["effect"], model.available(pid))
                        if target["effect"] > 0
                        else -target["effect"]
                    )
                    model.balance[pid] += effect
                    record(entry, pid, effect)
                elif kind == "adjust":
                    owned = [e for e in model.entries if e["participant"] == pid]
                    if not owned:
                        continue
                    direction, amount = rng.choice(list(Direction)), rng.randint(1, 40)
                    attempted = amount if direction == Direction.DEBIT else None
                    with posting([pid], manager) as session:
                        entry = session.adjust(
                            participant=pid,
                            direction=direction,
                            amount=amount,
                            linked_entry_id=rng.choice(owned)["id"],
                            source=src(),
                            correlation_id=cid(),
                            reason="Property test",
                        )
                    effect = amount if direction == Direction.CREDIT else -amount
                    model.balance[pid] += effect
                    record(entry, pid, effect)
                elif kind == "replay":
                    if not credits_done:
                        continue
                    owner, source, amount, entry_type = rng.choice(credits_done)
                    pid = owner
                    with posting([owner]) as session:
                        again = session.credit(
                            participant=owner,
                            type=entry_type,
                            amount=amount,
                            source=source,
                            correlation_id=cid(),
                        )
                    assert again.replayed
                else:  # a spend far above anything available
                    attempted = 10**9
                    with posting([pid]) as session:
                        session.hold(
                            participant=pid,
                            kind=HoldKind.REDEMPTION,
                            amount=10**9,
                            source=src(),
                            correlation_id=cid(),
                        )
                    raise AssertionError("an impossible hold was accepted")
            except LedgerRefusal as refusal:
                assert refusal.reason == Refusal.INSUFFICIENT_COINS, (seed, step, kind)
                # an engine that refuses too eagerly fails here: the spend really exceeded what was available
                assert attempted is not None and attempted > model.available(pid), (seed, step, kind)
                assert (model.balance, model.held) == before  # a refusal leaves the state unchanged
            _check(model, pids if step % 50 == 49 else [pid], pid)
        assert verify.problems() == []
