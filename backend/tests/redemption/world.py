"""TEST-ONLY builders for the 4.12a redemption tests (plan section 13: builders live in a plain module,
never in a conftest, so the committed race suite can import them too). Test modules import them absolutely
(`from tests.redemption.world import ...`).

Rows are written through the ORM as the owner role (the tests probe the database layer, so they plant rows
the services will later write). Every ledger entry is real: a participant is credited, a hold is posted
through the engine, and a resolution is posted through the engine."""

from __future__ import annotations

import itertools
import secrets
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta

from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.ledger import clock, keys, sources
from apps.ledger.sources import Source
from apps.ledger.types import EntryType, HoldKind
from apps.redemption import tokens
from apps.redemption.models import Allocation, InventoryItem, Redemption, StockMovement, Vendor
from apps.redemption.services import inventory
from tests.access.helpers import signed_in
from tests.ledger.correction_helpers import call
from tests.ledger.helpers import cid, credit, make_participant, make_staff, posting

# The service registers this in RedemptionConfig.ready() at CP-3; the CP-1 tests post holds themselves.
sources.register("redemption", "A coin redemption at a stall (4.12a)")
sources.register("probe", "A test-only business event (the funding credits of the builders)")

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_n = itertools.count(1)


def new_ref(prefix: str) -> str:
    return keys.new_ref(prefix)


def new_code() -> str:
    return "".join(secrets.choice(CROCKFORD) for _ in range(6))


def new_token() -> str:
    return "".join(secrets.choice(CROCKFORD) for _ in range(26))


def new_key() -> str:
    return f"key{next(_n):05d}{secrets.token_hex(4)}"


def make_vendor(account: Account | None = None, **override) -> Vendor:
    values = {
        "ref": new_ref("VN-"),
        "account": account or make_staff(Role.VENDOR),
        "stall_name": "Merch stall",
        "location": "Main lawn",
        "operating_hours": "10:00 to 18:00",
        "state": "ACTIVE",
        "qr_token": new_token(),
        "qr_rotated_at": _now(),
        "version": 1,
    }
    values.update(override)
    return Vendor.objects.create(**values)


def _now():
    from django.utils import timezone

    return timezone.now()


def item_values(scope: str = "PLATFORM", total: int = 10, **override) -> dict:
    values = {
        "ref": new_ref("IT-"),
        "name": "Hoodie",
        "description": "",
        "category": "MERCHANDISE",
        "price_coins": 70,
        "stock_scope": scope,
        "low_stock_threshold": 5,
        "stock_total": total if scope == "PLATFORM" else 0,
        "stock_remaining": total if scope == "PLATFORM" else 0,
        "reserved": 0,
        "dispensed": 0,
        "archived_at": None,
        "version": 1,
        "created_by": make_staff(Role.ADMIN),
    }
    values.update(override)
    return values


def make_item(scope: str = "PLATFORM", total: int = 10, **override) -> InventoryItem:
    return InventoryItem.objects.create(**item_values(scope, total, **override))


def make_allocation(item: InventoryItem, vendor: Vendor, **override) -> Allocation:
    per_vendor = item.stock_scope == "PER_VENDOR"
    values = {
        "item": item,
        "item_scope": item.stock_scope,
        "vendor": vendor,
        "active": True,
        "stock_total": 0,
        "stock_remaining": 0,
        "reserved": 0,
        "dispensed": 0,
    }
    if per_vendor:
        values.update(stock_total=5, stock_remaining=5)
    values.update(override)
    return Allocation.objects.create(**values)


@dataclass
class World:
    participant: Account
    vendor: Vendor
    item: InventoryItem
    allocation: Allocation
    redemption: Redemption
    hold_id: int
    hold_entry_id: int


def make_world(price: int = 70, scope: str = "PLATFORM", funds: int = 500) -> World:
    """A participant with coins, a stall, an item, the assignment, and one PENDING redemption whose hold is
    real (RD-6)."""
    participant = make_participant()
    credit(participant, funds, EntryType.TOPUP_CREDIT)
    vendor = make_vendor()
    item = make_item(scope, price_coins=price)
    allocation = make_allocation(item, vendor)
    ref = new_ref("RD-")
    with posting([participant]) as session:
        hold = session.hold(
            participant=participant.pk,
            kind=HoldKind.REDEMPTION,
            amount=price,
            source=Source("redemption", ref),
            correlation_id=cid(),
        )
    redemption = Redemption.objects.create(
        **redemption_values(participant, vendor, item, allocation, hold, price=price, ref=ref)
    )
    return World(participant, vendor, item, allocation, redemption, hold.id, hold.hold_entry_id)


def funded_participant(
    *,
    balance: int = 500,
    full_name: str | None = None,
    email: str | None = None,
    sap: str | None = None,
) -> Account:
    participant = make_participant()
    updates = {}
    if full_name is not None:
        updates["full_name"] = full_name
    if email is not None:
        updates["email"] = email
    if sap is not None:
        updates["sap_id"] = sap
    if updates:
        Account.objects.filter(pk=participant.pk).update(**updates)
        participant.refresh_from_db()
    if balance:
        credit(participant, balance, EntryType.TOPUP_CREDIT)
    return participant


def named_staff(role: str = Role.VOLUNTEER, *, full_name: str | None = None) -> Account:
    account = make_staff(role)
    if full_name is not None:
        Account.objects.filter(pk=account.pk).update(full_name=full_name)
        account.refresh_from_db()
    return account


def fresh_values(world: World, **override) -> dict:
    """The columns of another valid PENDING redemption of the world's participant, stall and item, backed by
    a NEW real hold (so the hold keys do not refuse it first)."""
    price = world.redemption.price_coins
    ref = new_ref("RD-")
    with posting([world.participant]) as session:
        hold = session.hold(
            participant=world.participant.pk,
            kind=HoldKind.REDEMPTION,
            amount=price,
            source=Source("redemption", ref),
            correlation_id=cid(),
        )
    values = redemption_values(
        world.participant, world.vendor, world.item, world.allocation, hold, price=price, ref=ref
    )
    values.update(override)
    return values


def redemption_values(
    participant, vendor, item, allocation, hold, *, price: int, ref: str | None = None
) -> dict:
    return {
        "ref": ref or new_ref("RD-"),
        "participant": participant,
        "vendor": vendor,
        "item": item,
        "allocation": allocation,
        "price_coins": price,
        "code": new_code(),
        "state": "PENDING",
        "hold_id": hold.id,
        "hold_entry_id": hold.hold_entry_id,
        "start_key": new_key(),
        "start_hash": "0" * 64,
        "correlation_id": uuid.uuid4(),
    }


def clone_values(world: World, **override) -> dict:
    """The columns of a valid PENDING redemption that shares the world's hold (a probe that is refused by a
    CHECK never reaches a unique index), with fresh ref, code and start key."""
    r = world.redemption
    values = redemption_values(
        world.participant,
        world.vendor,
        world.item,
        world.allocation,
        type("H", (), {"id": world.hold_id, "hold_entry_id": world.hold_entry_id}),
        price=r.price_coins,
    )
    values.update(override)
    return values


def resolve_in_ledger(world: World, *, settle: bool) -> dict[str, int]:
    """Post the ledger side of a resolution through the engine: DEBIT and VENDOR_SETTLEMENT, or RETURN."""
    r = world.redemption
    with posting([world.participant]) as session:
        if settle:
            debit = session.settle(hold_id=world.hold_id, correlation_id=cid())
            note = session.note(
                participant=world.participant.pk,
                type=EntryType.VENDOR_SETTLEMENT,
                amount=r.price_coins,
                source=Source("redemption", r.ref),
                correlation_id=cid(),
            )
            return {"debit": debit.id, "settlement": note.id}
        released = session.release(hold_id=world.hold_id, correlation_id=cid())
        return {"return": released.id}


def movement_values(item: InventoryItem, **override) -> dict:
    """A valid RESTOCK of 3 free units by a staff account (a platform pool unless overridden)."""
    values = {
        "ref": new_ref("MV-"),
        "item": item,
        "item_scope": item.stock_scope,
        "vendor": None,
        "allocation": None,
        "redemption": None,
        "kind": "RESTOCK",
        "direction": None,
        "quantity": 3,
        "d_total": 3,
        "d_remaining": 3,
        "d_reserved": 0,
        "d_dispensed": 0,
        "reason": "Delivery",
        "actor_type": "STAFF",
        "actor": item.created_by,
        "request_key": new_key(),
        "request_hash": "a" * 64,
        "correlation_id": uuid.uuid4(),
    }
    values.update(override)
    return values


def make_movement(item: InventoryItem, **override) -> StockMovement:
    return StockMovement.objects.create(**movement_values(item, **override))


def refusal(action) -> str | None:
    """Run `action()` in a savepoint; return the NAME of the constraint that refused it (or the SQLSTATE of a
    trigger or privilege refusal), or None when it was accepted. A removed rule therefore fails its probe."""
    try:
        with transaction.atomic():
            action()
    except DatabaseError as exc:
        cause = exc.__cause__
        diag = getattr(cause, "diag", None)
        return getattr(diag, "constraint_name", None) or getattr(cause, "sqlstate", None)
    return None


# --- The flow's scene: a stall, an item with stock, a funded participant, HTTP callers ---------------


@dataclass
class Scene:
    participant: Account
    vendor: Vendor
    item: InventoryItem
    allocation: Allocation
    admin: Account

    @property
    def payload(self) -> str:
        """What a participant's device scans (the stall's current QR payload)."""
        return tokens.sign(Vendor.objects.get(pk=self.vendor.pk).qr_token)

    def stock(self, quantity: int, *, vendor: Vendor | None = None) -> None:
        """Put stock in through the real adjustment service (a RESTOCK movement), so the counters and the
        movements agree."""
        data = {"kind": "RESTOCK", "quantity": quantity, "reason": "Delivery"}
        if self.item.stock_scope == "PER_VENDOR":
            data["vendor"] = (vendor or self.vendor).ref
        inventory.adjust_stock(
            actor_id=self.admin.pk,
            item_ref=self.item.ref,
            data=data,
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        )


def make_scene(
    *,
    price: int = 70,
    stock: int = 10,
    funds: int = 500,
    scope: str = "PLATFORM",
    vendor_state: str = "ACTIVE",
) -> Scene:
    admin = make_staff(Role.ADMIN)
    participant = make_participant()
    if funds:
        credit(participant, funds, EntryType.TOPUP_CREDIT)
    vendor = make_vendor(state=vendor_state)
    item = make_item(scope, 0, price_coins=price, created_by=admin, stock_total=0, stock_remaining=0)
    allocation = make_allocation(item, vendor, stock_total=0, stock_remaining=0)
    scene = Scene(participant, vendor, item, allocation, admin)
    if stock:
        scene.stock(stock)
    return scene


def http(person: Account):
    """A signed-in client (CSRF enforced) for the account."""
    return signed_in(person).client


def send(client, method: str, url: str, body=None, *, key: str | None = None):
    return call(client, method, url, body, key=key)


def start_body(scene: Scene, **override) -> dict:
    return {"token": scene.payload, "item": scene.item.ref, **override}


def start_via_api(client, scene: Scene, *, key: str | None = None):
    return send(client, "POST", "/api/redemptions", start_body(scene), key=key or new_key())


@contextmanager
def in_the_past(monkeypatch, minutes: int):
    """Everything started inside this block is stamped `minutes` minutes ago, so a hold started in it is
    already expired (the posting instant is the one test hook of the ledger clock, 4.4a LG-10)."""
    past = timezone.now() - timedelta(minutes=minutes)
    with monkeypatch.context() as patched:
        patched.setattr(clock, "posting_instant", lambda: past)
        yield


def now():
    return timezone.now()
