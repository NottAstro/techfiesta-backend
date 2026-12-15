"""Redemption, inventory and vendors: SRS section 11, section 16.2 "Vendor", "InventoryItem", "Redemption";
plan docs/phase-4/4.12-REDEMPTION-CP0-PLAN.md sections 3 and 4.

* `Vendor` (RD-2): one stall per VENDOR account. `InventoryItem` (RD-4): the FR-DATA-13 lock target, always
  carrying the four stock counters. `Allocation` (TB-25): the item-to-stall assignment, carrying the stall's
  counters for PER_VENDOR items. `Redemption` (RD-6): changes once, from PENDING to a resolved state, under a
  guard trigger. `StockMovement` (RD-5): append-only for every role (privileges and triggers).
* Only the unique constraints and indexes are declared here. The CHECK constraints, the triggers and the
  composite foreign keys are written in the migrations as SQL (`0001`, `0002`; TD-41 (a)). The ledger-entry
  columns of a redemption are plain integers here: their composite keys to the ledger are in `0002`.
* Only `created_at` and `updated_at` have a database default; the services write every other value.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

_ACCOUNT = settings.AUTH_USER_MODEL


class Vendor(models.Model):
    ref = models.CharField(max_length=11)  # VN-XXXXXXXX
    account = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    stall_name = models.CharField(max_length=120)
    location = models.CharField(max_length=200)
    operating_hours = models.CharField(max_length=200)  # display only (OQ-2)
    state = models.CharField(max_length=9)  # ACTIVE or SUSPENDED (FR-RDM-6)
    qr_token = models.CharField(max_length=26)  # 130 random bits, Crockford (RD-3)
    qr_rotated_at = models.DateTimeField()
    version = models.IntegerField()
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="redemption_vendor_ref_key"),
            models.UniqueConstraint(fields=["account"], name="redemption_vendor_account_key"),
            # A rotation is a key update, so it takes the stall FOR UPDATE (R2).
            models.UniqueConstraint(fields=["qr_token"], name="redemption_vendor_qr_key"),
        ]

    def __str__(self) -> str:
        return self.ref


class InventoryItem(models.Model):
    ref = models.CharField(max_length=11)  # IT-XXXXXXXX
    name = models.CharField(max_length=120)
    description = models.TextField()
    category = models.CharField(max_length=11)  # MERCHANDISE, SWAG, FOOD_COUPON or OTHER (FR-RDM-1)
    price_coins = models.BigIntegerField()
    stock_scope = models.CharField(max_length=10)  # PLATFORM or PER_VENDOR (FR-RDM-18)
    low_stock_threshold = models.IntegerField()
    stock_total = models.IntegerField()
    stock_remaining = models.IntegerField()
    reserved = models.IntegerField()
    dispensed = models.IntegerField()
    archived_at = models.DateTimeField(null=True)
    version = models.IntegerField()
    created_by = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="redemption_item_ref_key"),
            # The target of the allocation's and the movement's scope keys (0002).
            models.UniqueConstraint(fields=["id", "stock_scope"], name="redemption_item_scope_key"),
        ]

    def __str__(self) -> str:
        return self.ref


class Allocation(models.Model):
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    item_scope = models.CharField(max_length=10)  # copied from the item and FK-checked (0002)
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="+")
    active = models.BooleanField()
    stock_total = models.IntegerField()
    stock_remaining = models.IntegerField()
    reserved = models.IntegerField()
    dispensed = models.IntegerField()
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["item", "vendor"], name="redemption_allocation_pair_key"),
            models.UniqueConstraint(fields=["id", "item", "vendor"], name="redemption_allocation_owner_key"),
        ]

    def __str__(self) -> str:
        return f"allocation {self.pk}"


class Redemption(models.Model):
    ref = models.CharField(max_length=11)  # RD-XXXXXXXX
    participant = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    allocation = models.ForeignKey(Allocation, on_delete=models.PROTECT, related_name="+")
    price_coins = models.BigIntegerField()  # snapshot of the price, equal to the hold amount (RD-8)
    code = models.CharField(max_length=6)  # RD-7, unique over all redemptions
    state = models.CharField(max_length=9)  # PENDING, CONFIRMED, CANCELLED or EXPIRED
    hold = models.ForeignKey("ledger.Hold", on_delete=models.PROTECT, related_name="+")
    # The ledger entries are plain integers: each is bound to the participant and the price by a composite key
    # in 0002 (a NULL means "not resolved yet").
    hold_entry_id = models.BigIntegerField()
    debit_entry_id = models.BigIntegerField(null=True)
    settlement_entry_id = models.BigIntegerField(null=True)
    return_entry_id = models.BigIntegerField(null=True)
    operator_account = models.ForeignKey(_ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    confirmed_by = models.ForeignKey(_ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    confirm_method = models.CharField(max_length=9, null=True)  # noqa: DJ001  CODE or SELECTION (RD-10)
    start_key = models.CharField(max_length=64)
    start_hash = models.CharField(max_length=64)
    confirm_key = models.CharField(max_length=64, null=True)  # noqa: DJ001
    correlation_id = models.UUIDField()
    confirmed_at = models.DateTimeField(null=True)
    cancelled_at = models.DateTimeField(null=True)
    expired_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="redemption_ref_key"),
            models.UniqueConstraint(fields=["code"], name="redemption_code_key"),  # RD-7: never reusable
            models.UniqueConstraint(fields=["hold"], name="redemption_hold_key"),
            models.UniqueConstraint(fields=["hold_entry_id"], name="redemption_hold_entry_key"),
            models.UniqueConstraint(fields=["participant", "start_key"], name="redemption_start_key"),
            models.UniqueConstraint(fields=["id", "item"], name="redemption_item_key"),
            # The columns set at resolution have PARTIAL unique indexes, so the confirm and cancel UPDATE
            # is not a key update and stays FOR NO KEY UPDATE (4.4b M-1).
            models.UniqueConstraint(
                fields=["debit_entry_id"],
                condition=Q(debit_entry_id__isnull=False),
                name="redemption_debit_once",
            ),
            models.UniqueConstraint(
                fields=["settlement_entry_id"],
                condition=Q(settlement_entry_id__isnull=False),
                name="redemption_settlement_once",
            ),
            models.UniqueConstraint(
                fields=["return_entry_id"],
                condition=Q(return_entry_id__isnull=False),
                name="redemption_return_once",
            ),
            models.UniqueConstraint(
                fields=["vendor", "confirm_key"],
                condition=Q(confirm_key__isnull=False),
                name="redemption_confirm_key",
            ),
        ]
        indexes = [
            models.Index(
                fields=["vendor", "created_at"],
                condition=Q(state="PENDING"),
                name="redemption_pending_by_vendor",
            ),
            models.Index(
                fields=["participant"], condition=Q(state="PENDING"), name="redemption_pending_by_user"
            ),
            models.Index(fields=["participant", "-created_at"], name="redemption_by_participant_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class StockMovement(models.Model):
    ref = models.CharField(max_length=11)  # MV-XXXXXXXX
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    item_scope = models.CharField(max_length=10)
    vendor = models.ForeignKey(Vendor, null=True, on_delete=models.PROTECT, related_name="+")
    allocation = models.ForeignKey(Allocation, null=True, on_delete=models.PROTECT, related_name="+")
    redemption = models.ForeignKey(Redemption, null=True, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10)  # RESTOCK, WRITE_OFF, CORRECTION, RESERVE, RETURN, DISPENSE
    direction = models.CharField(max_length=4, null=True)  # noqa: DJ001  UP or DOWN, CORRECTION only
    quantity = models.IntegerField()
    d_total = models.IntegerField()
    d_remaining = models.IntegerField()
    d_reserved = models.IntegerField()
    d_dispensed = models.IntegerField()
    reason = models.TextField()
    actor_type = models.CharField(max_length=11)  # PARTICIPANT, STAFF or SYSTEM
    actor = models.ForeignKey(_ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    request_key = models.CharField(max_length=64, null=True)  # noqa: DJ001
    request_hash = models.CharField(max_length=64, null=True)  # noqa: DJ001
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="redemption_movement_ref_key"),
            models.UniqueConstraint(
                fields=["redemption"], condition=Q(kind="RESERVE"), name="redemption_movement_one_reserve"
            ),
            models.UniqueConstraint(
                fields=["redemption"],
                condition=Q(kind__in=["RETURN", "DISPENSE"]),
                name="redemption_movement_one_resolution",  # FR-RDM-16
            ),
            models.UniqueConstraint(
                fields=["actor", "request_key"],
                condition=Q(request_key__isnull=False),
                name="redemption_movement_request",
            ),
        ]
        indexes = [
            models.Index(fields=["vendor", "kind", "created_at"], name="redemption_movement_vendor_idx"),
            models.Index(fields=["item", "created_at"], name="redemption_movement_item_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class StallOperator(models.Model):
    """Admin-made, stall-scoped Volunteer operator assignment (4.12b2 §D.2; ED-C16, O-2, O-9)."""

    ref = models.CharField(max_length=11)  # SO-XXXXXXXX
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="+")
    account = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    assigned_by = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    assigned_at = models.DateTimeField()
    assign_reason = models.TextField()
    ended_at = models.DateTimeField(null=True)
    ended_by = models.ForeignKey(_ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    end_reason = models.TextField(null=True)  # noqa: DJ001

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="redemption_operator_ref_key"),
            models.UniqueConstraint(
                fields=["account"], condition=Q(ended_at__isnull=True), name="redemption_operator_one_live"
            ),
        ]
        indexes = [
            models.Index(fields=["vendor", "ended_at"], name="redemption_operator_vendor_idx"),
        ]

    def __str__(self) -> str:
        return self.ref
