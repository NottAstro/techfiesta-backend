# ruff: noqa: S608  (fixed SQL text)
"""The redemption triggers and composite foreign keys (4.12a plan section 4; RD-4 to RD-6; TD-41 (a)). Rows
are planted as the owner role in savepoints; every refusal is asserted by the constraint name or the
SQLSTATE of the trigger (23001 restrict_violation), so a removed rule fails its probe."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.redemption.models import Allocation, InventoryItem, Redemption, StockMovement, Vendor
from tests.ledger.helpers import all_immediate, credit, make_participant
from tests.redemption.world import (
    fresh_values,
    make_allocation,
    make_item,
    make_movement,
    make_vendor,
    make_world,
    new_key,
    refusal,
    resolve_in_ledger,
)

pytestmark = pytest.mark.django_db

RESTRICT = "23001"
LATER = "2026-12-11T00:00:00Z"


def _sql(statement: str, params=()) -> str | None:
    def run():
        with connection.cursor() as cursor:
            cursor.execute(statement, params)

    return refusal(run)


# --- Append-only movements, no delete or truncate ---------------------------------------------------------


@pytest.mark.srs("FR-RDM-22", "FR-DATA-16", scope="infrastructure")
def test_a_stock_movement_is_append_only_for_every_role_the_owner_included():
    movement = make_movement(make_item())
    all_immediate()  # TRUNCATE refuses while a deferred foreign-key check is pending (55006)
    assert _sql("UPDATE redemption_stockmovement SET reason = 'x' WHERE id = %s", [movement.pk]) == RESTRICT
    assert _sql("DELETE FROM redemption_stockmovement WHERE id = %s", [movement.pk]) == RESTRICT
    assert _sql("TRUNCATE redemption_stockmovement") == RESTRICT
    assert StockMovement.objects.get(pk=movement.pk).reason == "Delivery"


@pytest.mark.srs("FR-DATA-21", "FR-RDM-16", scope="infrastructure")
def test_no_redemption_table_can_be_truncated_and_none_loses_a_row_to_delete():
    world = make_world()
    all_immediate()
    for table in (
        "redemption_vendor",
        "redemption_inventoryitem",
        "redemption_allocation",
        "redemption_redemption",
        "redemption_stockmovement",
    ):
        # CASCADE, because a referenced table is refused earlier (0A000) and the guard must be what stops it
        assert _sql(f"TRUNCATE {table} CASCADE") == RESTRICT, table
    assert _sql("DELETE FROM redemption_vendor WHERE id = %s", [world.vendor.pk]) == RESTRICT
    assert _sql("DELETE FROM redemption_inventoryitem WHERE id = %s", [world.item.pk]) == RESTRICT
    assert _sql("DELETE FROM redemption_allocation WHERE id = %s", [world.allocation.pk]) == RESTRICT
    assert _sql("DELETE FROM redemption_redemption WHERE id = %s", [world.redemption.pk]) == RESTRICT
    assert (Vendor.objects.count(), InventoryItem.objects.count(), Allocation.objects.count()) == (1, 1, 1)


# --- Vendor, item, allocation guards ----------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-3", scope="infrastructure")
def test_a_vendor_keeps_its_ref_and_its_account_but_its_stall_data_can_change():
    vendor = make_vendor()
    other = make_vendor()
    assert _sql("UPDATE redemption_vendor SET ref = 'VN-00000000' WHERE id = %s", [vendor.pk]) == RESTRICT
    assert (
        _sql("UPDATE redemption_vendor SET account_id = %s WHERE id = %s", [other.account_id, vendor.pk])
        == RESTRICT
    )
    assert (
        _sql("UPDATE redemption_vendor SET stall_name = 'Renamed', version = 2 WHERE id = %s", [vendor.pk])
        is None
    )
    assert _sql("UPDATE redemption_vendor SET qr_token = %s WHERE id = %s", ["0" * 26, vendor.pk]) is None


@pytest.mark.srs("FR-RDM-19", "FR-RDM-18", scope="infrastructure")
def test_an_item_keeps_its_ref_and_creator_and_changes_scope_only_before_its_first_movement():
    item = make_item()
    other = make_item()
    assert (
        _sql("UPDATE redemption_inventoryitem SET ref = 'IT-00000000' WHERE id = %s", [item.pk]) == RESTRICT
    )
    assert (
        _sql(
            "UPDATE redemption_inventoryitem SET created_by_id = %s WHERE id = %s",
            [make_vendor().account_id, item.pk],
        )
        == RESTRICT
    )
    assert (
        _sql("UPDATE redemption_inventoryitem SET name = 'New name', version = 2 WHERE id = %s", [item.pk])
        is None
    )
    make_movement(other)
    assert (
        _sql("UPDATE redemption_inventoryitem SET stock_scope = 'PER_VENDOR' WHERE id = %s", [other.pk])
        == RESTRICT
    )
    # With no movement the change is allowed (the counters are all zero for an unstocked per-stall item).
    empty = make_item(stock_total=0, stock_remaining=0)
    assert (
        _sql("UPDATE redemption_inventoryitem SET stock_scope = 'PER_VENDOR' WHERE id = %s", [empty.pk])
        is None
    )


@pytest.mark.srs("FR-RDM-18", "FR-RDM-23", scope="infrastructure")
def test_a_scope_change_cascades_to_the_allocations_while_their_counters_are_zero():
    item = make_item(stock_total=0, stock_remaining=0)
    allocation = make_allocation(item, make_vendor())
    assert (
        _sql("UPDATE redemption_inventoryitem SET stock_scope = 'PER_VENDOR' WHERE id = %s", [item.pk])
        is None
    )
    assert Allocation.objects.get(pk=allocation.pk).item_scope == "PER_VENDOR"


@pytest.mark.srs("FR-RDM-18", "FR-RDM-23", scope="infrastructure")
def test_a_scope_change_is_refused_while_an_allocation_holds_stock():
    item = make_item("PER_VENDOR")
    allocation = make_allocation(item, make_vendor())  # five free units
    assert (
        _sql("UPDATE redemption_inventoryitem SET stock_scope = 'PLATFORM' WHERE id = %s", [item.pk])
        == RESTRICT
    )
    assert Allocation.objects.get(pk=allocation.pk).item_scope == "PER_VENDOR"


@pytest.mark.srs("FR-RDM-23", scope="infrastructure")
def test_an_allocation_keeps_its_item_and_its_stall():
    item, other_item = make_item("PER_VENDOR"), make_item("PER_VENDOR")
    vendor, other_vendor = make_vendor(), make_vendor()
    allocation = make_allocation(item, vendor)
    assert _sql(
        "UPDATE redemption_allocation SET item_id = %s WHERE id = %s", [other_item.pk, allocation.pk]
    ) == (RESTRICT)
    assert _sql(
        "UPDATE redemption_allocation SET vendor_id = %s WHERE id = %s", [other_vendor.pk, allocation.pk]
    ) == (RESTRICT)
    assert _sql("UPDATE redemption_allocation SET active = false WHERE id = %s", [allocation.pk]) is None


# --- Redemption guard -------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-16", "FR-RDM-15", scope="infrastructure")
def test_a_redemption_changes_once_from_pending_and_never_afterwards():
    world = make_world()
    r = world.redemption
    entries = resolve_in_ledger(world, settle=False)
    cancel = (
        "UPDATE redemption_redemption SET state = 'CANCELLED', return_entry_id = %s, cancelled_at = now(), "
        "updated_at = now() WHERE id = %s"
    )
    # Identity columns are fixed even on the one allowed change; a price edit cannot rewrite history.
    assert (
        _sql(
            "UPDATE redemption_redemption SET state = 'CANCELLED', return_entry_id = %s,"
            " cancelled_at = now(), price_coins = 71 WHERE id = %s",
            [entries["return"], r.pk],
        )
        == RESTRICT
    )
    assert _sql("UPDATE redemption_redemption SET code = 'ZZZZZZ' WHERE id = %s", [r.pk]) == RESTRICT
    assert _sql(
        "UPDATE redemption_redemption SET participant_id = %s WHERE id = %s", [make_participant().pk, r.pk]
    ) == (RESTRICT)
    assert _sql(cancel, [entries["return"], r.pk]) is None
    # A resolved redemption never changes again.
    assert _sql("UPDATE redemption_redemption SET updated_at = now() WHERE id = %s", [r.pk]) == RESTRICT
    assert (
        _sql(
            "UPDATE redemption_redemption SET state = 'EXPIRED', cancelled_at = NULL, expired_at = now()"
            " WHERE id = %s",
            [r.pk],
        )
        == RESTRICT
    )
    assert Redemption.objects.get(pk=r.pk).state == "CANCELLED"


@pytest.mark.srs("FR-RDM-13", "FR-RDM-16", scope="infrastructure")
def test_a_pending_redemption_cannot_be_rewritten_as_pending_and_confirmation_is_one_change():
    world = make_world()
    assert (
        _sql("UPDATE redemption_redemption SET updated_at = now() WHERE id = %s", [world.redemption.pk])
        == RESTRICT
    )
    entries = resolve_in_ledger(world, settle=True)
    confirm = (
        "UPDATE redemption_redemption SET state = 'CONFIRMED', debit_entry_id = %s, settlement_entry_id = %s,"
        " confirmed_by_id = %s, operator_account_id = %s, confirm_method = 'CODE', confirm_key = %s,"
        " confirmed_at = now(), updated_at = now() WHERE id = %s"
    )
    params = [
        entries["debit"],
        entries["settlement"],
        world.vendor.account_id,
        world.vendor.account_id,
        new_key(),
        world.redemption.pk,
    ]
    assert _sql(confirm, params) is None
    assert Redemption.objects.get(pk=world.redemption.pk).state == "CONFIRMED"


# --- Composite foreign keys -------------------------------------------------------------------------------


COMPOSITE = {
    "redemption_allocation_scope_fk": ("redemption_allocation", "s"),
    "redemption_assignment_fk": ("redemption_redemption", "s"),
    "redemption_hold_entry_fk": ("redemption_redemption", "s"),
    "redemption_debit_fk": ("redemption_redemption", "s"),
    "redemption_settlement_fk": ("redemption_redemption", "s"),
    "redemption_return_fk": ("redemption_redemption", "s"),
    "redemption_hold_row_fk": ("redemption_redemption", "s"),
    "redemption_movement_scope_fk": ("redemption_stockmovement", "s"),
    "redemption_movement_allocation_fk": ("redemption_stockmovement", "s"),
    "redemption_movement_redemption_fk": ("redemption_stockmovement", "s"),
}


@pytest.mark.srs("FR-RDM-13", "FR-RDM-22", scope="infrastructure")
def test_every_composite_key_exists_not_deferrable_and_match_simple():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname, conrelid::regclass::text, confmatchtype, condeferrable, confupdtype "
            "FROM pg_constraint "
            "WHERE contype = 'f' AND conname = ANY(%s)",
            [list(COMPOSITE)],
        )
        rows = {name: (table, match, deferrable, update) for name, table, match, deferrable, update in cursor}
    assert set(rows) == set(COMPOSITE)
    for name, (table, match) in COMPOSITE.items():
        assert rows[name][:3] == (table, match, False), name
    # L-3 (adoption): the movement's scope key is ON UPDATE NO ACTION; the allocation's cascades.
    assert rows["redemption_movement_scope_fk"][3] == "a"
    assert rows["redemption_allocation_scope_fk"][3] == "c"


@pytest.mark.srs("FR-RDM-21", "FR-RDM-23", scope="infrastructure")
def test_an_allocation_must_carry_its_items_scope():
    item = make_item("PLATFORM")
    assert (
        refusal(
            lambda: make_allocation(
                item, make_vendor(), item_scope="PER_VENDOR", stock_total=5, stock_remaining=5
            )
        )
        == "redemption_allocation_scope_fk"
    )


@pytest.mark.srs("FR-RDM-11", "FR-RDM-21", scope="infrastructure")
def test_a_redemption_must_use_an_assigned_item_and_stall_pair():
    world = make_world()
    stranger = make_vendor()
    assert (
        refusal(lambda: Redemption.objects.create(**fresh_values(world, vendor=stranger)))
        == "redemption_assignment_fk"
    )
    other_item = make_item()
    assert (
        refusal(lambda: Redemption.objects.create(**fresh_values(world, item=other_item)))
        == "redemption_assignment_fk"
    )
    assert Redemption.objects.create(**fresh_values(world)).pk


@pytest.mark.srs("FR-RDM-11", "FR-LDG-4", scope="infrastructure")
def test_every_ledger_entry_of_a_redemption_is_this_participants_at_this_price():
    world = make_world()
    stranger = make_participant()
    # A hold entry at another price, or another participant's, is refused (the hold entry key binds both).
    assert (
        refusal(
            lambda: Redemption.objects.create(
                **fresh_values(world, price_coins=world.redemption.price_coins + 1)
            )
        )
        == "redemption_hold_entry_fk"
    )
    assert (
        refusal(lambda: Redemption.objects.create(**fresh_values(world, participant=stranger)))
        == "redemption_hold_entry_fk"
    )
    # An entry of the right participant and price that is not a hold entry names no hold row.
    plain = credit(world.participant, world.redemption.price_coins)
    assert (
        refusal(lambda: Redemption.objects.create(**fresh_values(world, hold_entry_id=plain.id)))
        == "redemption_hold_row_fk"
    )
    other = make_world()
    entries = resolve_in_ledger(other, settle=True)
    mine = resolve_in_ledger(world, settle=True)

    def confirm(**override):
        values = {
            "state": "CONFIRMED",
            "debit_entry_id": mine["debit"],
            "settlement_entry_id": mine["settlement"],
            "confirmed_by_id": world.vendor.account_id,
            "operator_account_id": world.vendor.account_id,
            "confirm_method": "CODE",
            "confirm_key": new_key(),
            "confirmed_at": LATER,
        }
        values.update(override)
        return lambda: Redemption.objects.filter(pk=world.redemption.pk).update(**values)

    assert refusal(confirm(debit_entry_id=entries["debit"])) == "redemption_debit_fk"
    assert refusal(confirm(settlement_entry_id=entries["settlement"])) == "redemption_settlement_fk"
    assert refusal(confirm()) is None


@pytest.mark.srs("FR-RDM-14", "FR-RDM-15", scope="infrastructure")
def test_a_return_entry_must_be_this_participants_at_this_price():
    world, other = make_world(), make_world()
    theirs = resolve_in_ledger(other, settle=False)
    mine = resolve_in_ledger(world, settle=False)

    def cancel(entry):
        return lambda: Redemption.objects.filter(pk=world.redemption.pk).update(
            state="CANCELLED", return_entry_id=entry, cancelled_at=LATER
        )

    assert refusal(cancel(theirs["return"])) == "redemption_return_fk"
    assert refusal(cancel(mine["return"])) is None


@pytest.mark.srs("FR-RDM-22", "FR-RDM-21", scope="infrastructure")
def test_a_movement_carries_its_items_scope_an_assigned_pair_and_a_redemption_of_the_same_item():
    world = make_world()
    per_vendor, other_per_vendor = make_item("PER_VENDOR"), make_item("PER_VENDOR")
    vendor = make_vendor()
    allocation = make_allocation(per_vendor, vendor)
    foreign = make_allocation(other_per_vendor, vendor)
    adjust = {"vendor": vendor, "allocation": allocation, "item_scope": "PER_VENDOR"}
    assert refusal(lambda: make_movement(world.item, **adjust)) == "redemption_movement_scope_fk"
    assert (
        refusal(lambda: make_movement(per_vendor, **{**adjust, "allocation": foreign}))
        == "redemption_movement_allocation_fk"
    )
    reserve = {
        "kind": "RESERVE",
        "quantity": 1,
        "d_total": 0,
        "d_remaining": -1,
        "d_reserved": 1,
        "vendor": world.vendor,
        "actor_type": "SYSTEM",
        "actor": None,
        "reason": "",
        "request_key": None,
        "request_hash": None,
    }
    assert (
        refusal(lambda: make_movement(make_item(), redemption=world.redemption, **reserve))
        == "redemption_movement_redemption_fk"
    )
    assert make_movement(world.item, redemption=world.redemption, **reserve).pk
    assert make_movement(per_vendor, **adjust).pk
