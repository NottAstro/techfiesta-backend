# ruff: noqa: S311  (seeded generators, not cryptography)
"""A seeded property test of the whole flow (4.12a plan section 13; RD-23): random operations against two
stalls, two items (one shared pool, one per stall) and three participants, as the restricted runtime role.
After every operation `redemption_verify` and the ledger verifier are clean, the held coins equal the waiting
redemptions, and every refusal is one of the documented codes (never a 500)."""

from __future__ import annotations

import random
import uuid

import pytest
from django.db import connection

from apps.accounts.models import Account, Role
from apps.core.errors import ApiError
from apps.ledger import tasks
from apps.ledger import verify as ledger_verify
from apps.redemption import tokens, verify
from apps.redemption.models import Allocation, InventoryItem, Redemption
from apps.redemption.services import flow, inventory
from tests.ledger.helpers import credit, make_participant, make_staff, state_of
from tests.redemption.world import in_the_past, make_allocation, make_item, make_vendor, new_key

pytestmark = pytest.mark.django_db

SEEDS = range(6)
OPERATIONS = 60
EXPECTED_REFUSALS = {"OUT_OF_STOCK", "INSUFFICIENT_COINS", "VALIDATION_FAILED", "VENDOR_SUSPENDED"}


class World:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.admin = make_staff(Role.ADMIN)
        self.stalls = [make_vendor(), make_vendor()]
        self.shared = make_item("PLATFORM", 0, price_coins=30, created_by=self.admin)
        self.per_stall = make_item("PER_VENDOR", 0, price_coins=45, created_by=self.admin)
        for item in (self.shared, self.per_stall):
            for stall in self.stalls:
                make_allocation(item, stall, stock_total=0, stock_remaining=0)
        self.participants = [make_participant() for _ in range(3)]
        for person in self.participants:
            credit(person, 1_000)
        self.restock(self.shared, None, 12)
        for stall in self.stalls:
            self.restock(self.per_stall, stall, 5)

    def restock(self, item, stall, quantity: int) -> None:
        data = {"kind": "RESTOCK", "quantity": quantity, "reason": "Delivery"}
        if stall is not None:
            data["vendor"] = stall.ref
        inventory.adjust_stock(
            actor_id=self.admin.pk,
            item_ref=item.ref,
            data=data,
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        )

    def payload(self, stall) -> str:
        return tokens.sign(type(stall).objects.get(pk=stall.pk).qr_token)

    def pending(self):
        return list(Redemption.objects.filter(state="PENDING").select_related("vendor"))


def _run(world: World, op: str, monkeypatch) -> None:
    rng = world.rng
    person = rng.choice(world.participants)
    stall = rng.choice(world.stalls)
    item = rng.choice([world.shared, world.per_stall])
    if op == "start":
        flow.start(
            participant=Account.objects.get(pk=person.pk),
            token=world.payload(stall),
            item_ref=item.ref,
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        )
    elif op == "cancel" and world.pending():
        row = rng.choice(world.pending())
        flow.cancel(
            participant=Account.objects.get(pk=row.participant_id), ref=row.ref, correlation_id=uuid.uuid4()
        )
    elif op == "confirm" and world.pending():
        row = rng.choice(world.pending())
        flow.confirm(
            stall_account=Account.objects.get(pk=row.vendor.account_id),
            ref=row.ref,
            code=row.code if rng.random() < 0.5 else None,
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        )
    elif op == "expire":
        with in_the_past(monkeypatch, 60):
            flow.start(
                participant=Account.objects.get(pk=person.pk),
                token=world.payload(stall),
                item_ref=item.ref,
                request_key=new_key(),
                correlation_id=uuid.uuid4(),
            )
        tasks.release_expired_holds()
    elif op == "adjust":
        kind = rng.choice(["RESTOCK", "WRITE_OFF", "CORRECTION"])
        data = {"kind": kind, "quantity": rng.randint(1, 4), "reason": "Property test"}
        if kind == "CORRECTION":
            data["direction"] = rng.choice(["UP", "DOWN"])
        if item.stock_scope == "PER_VENDOR":
            data["vendor"] = stall.ref
        inventory.adjust_stock(
            actor_id=world.admin.pk,
            item_ref=item.ref,
            data=data,
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        )
    elif op == "price":
        current = InventoryItem.objects.get(pk=item.pk)
        inventory.update_item(
            actor_id=world.admin.pk,
            ref=item.ref,
            data={"price_coins": rng.randint(10, 80), "version": current.version},
            correlation_id=uuid.uuid4(),
        )


@pytest.mark.srs("FR-RDM-21", "FR-RDM-16", "FR-LDG-9", scope="infrastructure")
@pytest.mark.parametrize("seed", SEEDS)
def test_random_operations_keep_stock_holds_and_balances_consistent(seed, monkeypatch, as_runtime_role):
    rng = random.Random(seed)
    world = World(rng)
    ops = ["start"] * 5 + ["cancel", "confirm", "confirm", "expire", "adjust", "price"]
    done = 0
    with as_runtime_role():
        for _ in range(OPERATIONS):
            op = rng.choice(ops)
            try:
                _run(world, op, monkeypatch)
                done += 1
            except ApiError as refusal:
                assert str(refusal.code) in EXPECTED_REFUSALS or refusal.status in (400, 404), (
                    op,
                    refusal.code,
                )
            assert verify.problems() == [], op
            assert ledger_verify.problems([p.pk for p in world.participants]) == [], op
            for person in world.participants:
                balance, held, _ = state_of(person)
                waiting = sum(
                    r.price_coins
                    for r in Redemption.objects.filter(participant_id=person.pk, state="PENDING")
                )
                assert held == waiting and 0 <= held <= balance, (op, person.pk)
            for item in InventoryItem.objects.all():
                assert min(item.stock_remaining, item.reserved, item.dispensed) >= 0
            for allocation in Allocation.objects.all():
                assert allocation.stock_remaining >= 0
    assert done > OPERATIONS // 3
    assert connection.in_atomic_block
