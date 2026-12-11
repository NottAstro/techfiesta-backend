"""Items, assignments and stock adjustments (4.12a plan sections 3, 5.3, 8.2, 10; RD-4, RD-5, RD-17, RD-18;
FR-RDM-18 to 24).

`MANAGE_INVENTORY` (Admin, Coin Manager) creates and edits items and adjusts stock; the scope, the low-stock
threshold and the assignments need `MANAGE_VENDORS` (Admin). The view admits the capability; the services
re-read the actor as stored now (AUD-30) and judge the finer rule.

Locks (plan 5.3): the acting account `FOR SHARE`; then G11 in order: the stalls ascending `FOR SHARE`
(PER_VENDOR
adjustments and assignment changes), the item `FOR NO KEY UPDATE`, the allocations ascending. No adjustment
posts to the ledger, so none takes G3. A stock movement is append-only; the counters are caches the item lock
protects (FR-DATA-13).
"""

from __future__ import annotations

import hashlib
import json
import uuid

from django.db import IntegrityError, transaction
from django.db.models import F
from django.db.models.functions import Now

from apps.accounts.models import Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.events import validation as v
from apps.ledger import clock, engine, keys
from apps.ledger.engine import constraint_of

from .. import locks
from ..constants import CATEGORIES, KEY_PATTERN, REF_PATTERNS, SCOPES
from ..errors import conflict, invalid, not_found
from ..models import Allocation, InventoryItem, StockMovement, Vendor
from .stalls import lock_accounts_share

STAFF = frozenset({Role.ADMIN, Role.COIN_MANAGER})
ADMINS = frozenset({Role.ADMIN})
KINDS = ("RESTOCK", "WRITE_OFF", "CORRECTION")
MAX_STOCK = 1_000_000
ADJUST_FIELDS = frozenset({"kind", "quantity", "direction", "vendor", "reason"})
ITEM_CREATE_FIELDS = frozenset(
    {"name", "description", "category", "price_coins", "stock_scope", "low_stock_threshold"}
)
ITEM_EDIT_FIELDS = ITEM_CREATE_FIELDS | {"archived", "reason", "version"}
ADMIN_ONLY_FIELDS = ("stock_scope", "low_stock_threshold")


# --- Views of an item
# ----------------------------------------------------------------------------------------


def _counters(row) -> dict:
    return {
        "stock_total": row.stock_total,
        "stock_remaining": row.stock_remaining,
        "reserved": row.reserved,
        "dispensed": row.dispensed,
    }


def item_json(item: InventoryItem) -> dict:
    allocations = Allocation.objects.filter(item_id=item.pk).select_related("vendor").order_by("vendor__ref")
    vendors = []
    for allocation in allocations:
        entry = {
            "ref": allocation.vendor.ref,
            "stall_name": allocation.vendor.stall_name,
            "active": allocation.active,
        }
        if item.stock_scope == "PER_VENDOR":
            entry["counters"] = _counters(allocation)
        vendors.append(entry)
    return {
        "ref": item.ref,
        "name": item.name,
        "description": item.description,
        "category": item.category,
        "price_coins": item.price_coins,
        "stock_scope": item.stock_scope,
        "low_stock_threshold": item.low_stock_threshold,
        **_counters(item),
        "vendors": vendors,
        "archived": item.archived_at is not None,
        "version": item.version,
    }


# --- Validation (before any query; a NUL character is a 400, never a 500)
# ------------------------------------


def _item_ref(raw: object) -> str:
    if not isinstance(raw, str) or not REF_PATTERNS["item"].fullmatch(raw):
        raise not_found("There is no such item.")
    return raw


def _vendor_ref(raw: object, field: str = "vendor") -> str:
    if not isinstance(raw, str) or not REF_PATTERNS["vendor"].fullmatch(raw):
        raise invalid(field, "Send the reference of a stall (VN-...).")
    return raw


def _request_key(raw: object) -> str:
    if not isinstance(raw, str) or not KEY_PATTERN.fullmatch(raw):
        raise invalid("idempotency_key", "An Idempotency-Key of 8 to 64 letters, digits, - or _ is required.")
    return raw


def _parse_item_fields(data: dict, *, creating: bool) -> dict:
    problems = v.Problems()
    values: dict = {}
    if creating or "name" in data:
        values["name"] = problems.run(v.text, "name", data.get("name"), max_length=120)
    if creating or "description" in data:
        values["description"] = problems.run(
            v.markdown, "description", data.get("description", ""), max_length=2000
        )
    if creating or "category" in data:
        values["category"] = problems.run(v.choice, "category", data.get("category"), CATEGORIES)
    if creating or "price_coins" in data:
        values["price_coins"] = problems.run(
            v.integer, "price_coins", data.get("price_coins"), low=1, high=1_000_000
        )
    if "stock_scope" in data:
        values["stock_scope"] = problems.run(v.choice, "stock_scope", data.get("stock_scope"), SCOPES)
    if "low_stock_threshold" in data:
        values["low_stock_threshold"] = problems.run(
            v.integer, "low_stock_threshold", data.get("low_stock_threshold"), low=0, high=100_000
        )
    problems.check()
    return values


def _require_admin_for(actor, values: dict) -> None:
    """FR-RDM-23, 24: the scope and the threshold are Admin-only; a Coin Manager sending either is 403."""
    if actor.role == Role.ADMIN:
        return
    for name in ADMIN_ONLY_FIELDS:
        if name in values:
            message = "Only an Admin may change this."
            raise ApiError(ErrorCode.FORBIDDEN, message, status=403, errors={name: message})


# --- Create and edit
# -----------------------------------------------------------------------------------------


def create_item(*, actor_id: int, data: dict, correlation_id: uuid.UUID) -> InventoryItem:
    v.reject_unknown(data, ITEM_CREATE_FIELDS)
    values = _parse_item_fields(data, creating=True)
    return engine.run(lambda: _create_item(actor_id, values, correlation_id))


def _create_item(actor_id: int, values: dict, correlation_id: uuid.UUID) -> InventoryItem:
    with transaction.atomic():
        lock_accounts_share(actor_id)
        actor = current_actor(actor_id, roles=STAFF)
        _require_admin_for(actor, values)
        item = InventoryItem.objects.create(
            ref=keys.new_ref("IT-"),
            name=values["name"],
            description=values["description"],
            category=values["category"],
            price_coins=values["price_coins"],
            stock_scope=values.get("stock_scope", "PLATFORM"),
            low_stock_threshold=values.get("low_stock_threshold", 5),
            stock_total=0,
            stock_remaining=0,
            reserved=0,
            dispensed=0,
            archived_at=None,
            version=1,
            created_by_id=actor.pk,
        )
        audit.record(
            AuditAction.REDEMPTION_ITEM_CREATED,
            actor=actor,
            correlation_id=correlation_id,
            target=("inventory_item", item.ref),
            metadata={
                "name": item.name,
                "category": item.category,
                "price_coins": item.price_coins,
                "stock_scope": item.stock_scope,
                "low_stock_threshold": item.low_stock_threshold,
            },
        )
        return item


def update_item(*, actor_id: int, ref: str, data: dict, correlation_id: uuid.UUID) -> InventoryItem:
    ref = _item_ref(ref)
    v.reject_unknown(data, ITEM_EDIT_FIELDS)
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise invalid("version", "Send the version you last read.")
    values = _parse_item_fields(data, creating=False)
    archived = None
    if "archived" in data:
        if not isinstance(data["archived"], bool):
            raise invalid("archived", "Must be true or false.")
        archived = data["archived"]
    reason = v.reason(
        data.get("reason"),
        required=archived is not None,
        message="A reason is required to archive or restore.",
    )
    if not values and archived is None:
        raise invalid("name", "Nothing to change.")
    return engine.run(lambda: _update_item(actor_id, ref, version, values, archived, reason, correlation_id))


def _update_item(actor_id, ref, version, values, archived, reason, correlation_id) -> InventoryItem:
    with transaction.atomic():
        lock_accounts_share(actor_id)
        actor = current_actor(actor_id, roles=STAFF)
        _require_admin_for(actor, values)
        pk = InventoryItem.objects.filter(ref=ref).values_list("pk", flat=True).first()
        if pk is None or not locks.lock_item(pk):
            raise not_found("There is no such item.")
        item = InventoryItem.objects.get(pk=pk)
        if item.version != version:
            raise conflict("version", "This item was changed by someone else. Reload and try again.")
        changes = {
            k: {"before": getattr(item, k), "after": x} for k, x in values.items() if getattr(item, k) != x
        }
        if "stock_scope" in changes and StockMovement.objects.filter(item_id=item.pk).exists():
            raise conflict("stock_scope", "The scope cannot change once the item has had any stock movement.")
        update = {k: x for k, x in values.items() if k in changes}
        if archived is not None and archived != (item.archived_at is not None):
            update["archived_at"] = clock.posting_instant() if archived else None
            changes["archived"] = {"before": item.archived_at is not None, "after": archived}
        if not update:
            raise conflict("name", "The request changes nothing.")
        InventoryItem.objects.filter(pk=item.pk).update(  # explicit columns: never `**` (TD-49 (a))
            name=update.get("name", item.name),
            description=update.get("description", item.description),
            category=update.get("category", item.category),
            price_coins=update.get("price_coins", item.price_coins),
            stock_scope=update.get("stock_scope", item.stock_scope),
            low_stock_threshold=update.get("low_stock_threshold", item.low_stock_threshold),
            archived_at=update.get("archived_at", item.archived_at),
            version=item.version + 1,
            updated_at=Now(),
        )
        audit.record(
            AuditAction.REDEMPTION_ITEM_CHANGED,
            actor=actor,
            correlation_id=correlation_id,
            target=("inventory_item", item.ref),
            reason=reason,
            metadata={"changes": changes},
        )
        return InventoryItem.objects.get(pk=item.pk)


# --- Assignments (FR-RDM-23)
# ---------------------------------------------------------------------------------


def set_vendors(*, actor_id: int, ref: str, data: dict, correlation_id: uuid.UUID) -> InventoryItem:
    """`PUT items/<ref>/vendors {vendors: [VN-...], reason?}`: the stalls that may offer the item."""
    ref = _item_ref(ref)
    v.reject_unknown(data, {"vendors", "reason"})
    raw = data.get("vendors")
    if not isinstance(raw, list) or len(raw) > 500:
        raise invalid("vendors", "Send a list of stall references.")
    refs = sorted({_vendor_ref(entry, "vendors") for entry in raw})
    reason = v.reason(data.get("reason"), required=False)
    return engine.run(lambda: _set_vendors(actor_id, ref, refs, reason, correlation_id))


def _set_vendors(actor_id, ref, refs, reason, correlation_id) -> InventoryItem:
    with transaction.atomic():
        lock_accounts_share(actor_id)
        actor = current_actor(actor_id, roles=ADMINS)
        item_pk = InventoryItem.objects.filter(ref=ref).values_list("pk", flat=True).first()
        if item_pk is None:
            raise not_found("There is no such item.")
        current = list(Allocation.objects.filter(item_id=item_pk).select_related("vendor"))
        wanted = {vendor.ref: vendor for vendor in Vendor.objects.filter(ref__in=refs)}
        if set(wanted) != set(refs):
            raise invalid("vendors", "Unknown stall reference.")
        involved = sorted({vendor.pk for vendor in wanted.values()} | {a.vendor_id for a in current})
        for vendor_id in involved:  # the stalls ascending `FOR SHARE`, then the item, then the allocations
            locks.lock_vendor(vendor_id, locks.SHARE)
        locks.lock_item(item_pk)
        allocations = {
            a.vendor.ref: a for a in Allocation.objects.filter(item_id=item_pk).select_related("vendor")
        }
        for allocation_pk in sorted(a.pk for a in allocations.values()):
            locks.lock_allocation(allocation_pk)
        item = InventoryItem.objects.get(pk=item_pk)
        added, removed = [], []
        for vendor_ref in sorted(set(refs) - {r for r, a in allocations.items() if a.active}):
            existing = allocations.get(vendor_ref)
            if existing is None:
                Allocation.objects.create(
                    item_id=item.pk,
                    item_scope=item.stock_scope,
                    vendor_id=wanted[vendor_ref].pk,
                    active=True,
                    stock_total=0,
                    stock_remaining=0,
                    reserved=0,
                    dispensed=0,
                )
            else:
                Allocation.objects.filter(pk=existing.pk).update(active=True, updated_at=Now())
            added.append(vendor_ref)
        for vendor_ref, allocation in sorted(allocations.items()):
            if allocation.active and vendor_ref not in refs:
                if allocation.stock_remaining or allocation.reserved:
                    raise conflict("vendors", f"Stall {vendor_ref} still holds stock for this item.")
                Allocation.objects.filter(pk=allocation.pk).update(active=False, updated_at=Now())
                removed.append(vendor_ref)
        if not added and not removed:
            raise conflict("vendors", "The request changes nothing.")
        InventoryItem.objects.filter(pk=item.pk).update(version=F("version") + 1, updated_at=Now())
        audit.record(
            AuditAction.REDEMPTION_ITEM_VENDORS_CHANGED,
            actor=actor,
            correlation_id=correlation_id,
            target=("inventory_item", item.ref),
            reason=reason,
            metadata={"added": added, "removed": removed},
        )
        return InventoryItem.objects.get(pk=item.pk)


# --- Stock adjustments (FR-RDM-22; RD-5)
# ---------------------------------------------------------------------


def _digest(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def adjust_stock(
    *, actor_id: int, item_ref: str, data: dict, request_key: str, correlation_id: uuid.UUID
) -> tuple[StockMovement, InventoryItem, bool]:
    """A restock, a write-off or a correction, with a reason and an Idempotency-Key. Returns the movement, the
    item and whether it was a replay."""
    item_ref = _item_ref(item_ref)
    v.reject_unknown(data, ADJUST_FIELDS)
    key = _request_key(request_key)
    problems = v.Problems()
    kind = problems.run(v.choice, "kind", data.get("kind"), KINDS)
    quantity = problems.run(v.integer, "quantity", data.get("quantity"), low=1, high=100_000)
    reason = v.reason(
        data.get("reason"), required=True, message="A reason is required for every stock adjustment."
    )
    direction = data.get("direction")
    if kind == "CORRECTION":
        direction = problems.run(v.choice, "direction", direction, ("UP", "DOWN"))
    elif direction is not None:
        problems.add("direction", "Only a correction has a direction.")
    vendor_ref = data.get("vendor")
    if vendor_ref is not None:
        vendor_ref = _vendor_ref(vendor_ref)
    problems.check()
    body = {
        "item": item_ref,
        "kind": kind,
        "quantity": quantity,
        "direction": direction,
        "vendor": vendor_ref,
        "reason": reason,
    }
    digest = _digest(body)
    return engine.run(
        lambda: _adjust(
            actor_id, item_ref, kind, quantity, direction, vendor_ref, reason, key, digest, correlation_id
        )
    )


def _replay(movement: StockMovement, item_pk: int, digest: str):
    if movement.request_hash != digest:
        raise conflict("idempotency_key", "This Idempotency-Key was already used for a different request.")
    return movement, InventoryItem.objects.get(pk=item_pk), True


def _adjust(actor_id, item_ref, kind, quantity, direction, vendor_ref, reason, key, digest, correlation_id):
    with transaction.atomic():
        lock_accounts_share(actor_id)
        actor = current_actor(actor_id, roles=STAFF)
        item0 = InventoryItem.objects.filter(ref=item_ref).first()
        if item0 is None:
            raise not_found("There is no such item.")
        per_vendor = item0.stock_scope == "PER_VENDOR"
        if per_vendor and vendor_ref is None:
            raise invalid("vendor", "Name the stall whose stock changes.")
        if not per_vendor and vendor_ref is not None:
            raise invalid("vendor", "This item has one shared pool; do not name a stall.")
        vendor = allocation0 = None
        if per_vendor:
            vendor = Vendor.objects.filter(ref=vendor_ref).first()
            allocation0 = (
                None
                if vendor is None
                else Allocation.objects.filter(item_id=item0.pk, vendor_id=vendor.pk).first()
            )
            if allocation0 is None:
                raise not_found("That stall has no stock of this item.", "vendor")
            locks.lock_vendor(vendor.pk, locks.SHARE)
        locks.lock_item(item0.pk)
        if per_vendor:
            locks.lock_allocation(allocation0.pk)
        # The replay check runs under the item lock (M-5), so two taps of one key serialise here.
        existing = StockMovement.objects.filter(actor_id=actor.pk, request_key=key).first()
        if existing is not None:
            return _replay(existing, item0.pk, digest)
        item = InventoryItem.objects.get(pk=item0.pk)
        allocation = Allocation.objects.get(pk=allocation0.pk) if per_vendor else None
        pool = allocation if per_vendor else item
        sign = 1 if kind == "RESTOCK" or (kind == "CORRECTION" and direction == "UP") else -1
        delta = sign * quantity
        if sign < 0 and quantity > pool.stock_remaining:
            raise conflict("quantity", f"Only {pool.stock_remaining} free units can be removed.")
        if sign > 0 and pool.stock_total + quantity > MAX_STOCK:
            raise conflict("quantity", f"A pool holds at most {MAX_STOCK} units.")
        before = _counters(pool)
        try:
            with transaction.atomic():
                movement = StockMovement.objects.create(
                    ref=keys.new_ref("MV-"),
                    item_id=item.pk,
                    item_scope=item.stock_scope,
                    vendor_id=vendor.pk if per_vendor else None,
                    allocation_id=allocation.pk if per_vendor else None,
                    redemption_id=None,
                    kind=kind,
                    direction=direction,
                    quantity=quantity,
                    d_total=delta,
                    d_remaining=delta,
                    d_reserved=0,
                    d_dispensed=0,
                    reason=reason,
                    actor_type="STAFF",
                    actor_id=actor.pk,
                    request_key=key,
                    request_hash=digest,
                    correlation_id=correlation_id,
                )
        except IntegrityError as exc:
            if constraint_of(exc) == "redemption_movement_request":  # M-5: read the winner
                winner = StockMovement.objects.filter(actor_id=actor.pk, request_key=key).first()
                if winner is not None:
                    return _replay(winner, item.pk, digest)
            raise
        for row_model, row in ((InventoryItem, item), (Allocation, allocation)):
            if row is None:
                continue
            row_model.objects.filter(pk=row.pk).update(
                stock_total=F("stock_total") + delta,
                stock_remaining=F("stock_remaining") + delta,
                updated_at=Now(),
            )
        item = InventoryItem.objects.get(pk=item.pk)
        after = _counters(Allocation.objects.get(pk=allocation.pk) if per_vendor else item)
        audit.record(
            AuditAction.REDEMPTION_STOCK_ADJUSTED,
            actor=actor,
            correlation_id=correlation_id,
            target=("inventory_item", item.ref),
            reason=reason,
            metadata={
                "kind": kind,
                "quantity": quantity,
                "direction": direction,
                "vendor": vendor_ref,
                "movement": movement.ref,
                "before": before,
                "after": after,
            },
        )
        return movement, item, False
