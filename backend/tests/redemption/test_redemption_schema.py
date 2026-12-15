# ruff: noqa: S608  (fixed SQL text)
"""The redemption database layer, probed with the ORM and raw SQL (4.12a plan sections 3 and 4; RD-2, RD-4 to
RD-8). Each probe plants one row that violates exactly one rule, as the owner role in a savepoint, and asserts
the NAME of the constraint that refused it, so a removed rule fails its probe. A probe that is accepted keeps
its row, so each test ends with the valid case."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.redemption.models import Redemption, StockMovement
from tests.redemption.world import (
    clone_values,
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

RESTRICT_VIOLATION = "23001"
UNIQUE_VIOLATION = "23505"


def _count(model) -> int:
    return model.objects.count()


# --- Vendor -----------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-3", "FR-RDM-6", scope="infrastructure")
@pytest.mark.parametrize(
    ("override", "constraint"),
    [
        ({"state": "CLOSED"}, "redemption_vendor_shape"),
        ({"ref": "VN-0000000"}, "redemption_vendor_shape"),
        ({"ref": "RD-00000000"}, "redemption_vendor_shape"),
        ({"qr_token": "ABC"}, "redemption_vendor_shape"),
        ({"qr_token": "I" * 26}, "redemption_vendor_shape"),  # I is not a Crockford character
        ({"stall_name": "   "}, "redemption_vendor_shape"),
        ({"version": 0}, "redemption_vendor_shape"),
    ],
)
def test_the_vendor_shape_check_refuses(override, constraint):
    assert refusal(lambda: make_vendor(**override)) == constraint
    assert make_vendor().pk


@pytest.mark.srs("FR-RDM-3", scope="infrastructure")
def test_one_stall_per_account_and_unique_ref_and_token():
    vendor = make_vendor()
    assert refusal(lambda: make_vendor(account=vendor.account)) == "redemption_vendor_account_key"
    assert refusal(lambda: make_vendor(ref=vendor.ref)) == "redemption_vendor_ref_key"
    assert refusal(lambda: make_vendor(qr_token=vendor.qr_token)) == "redemption_vendor_qr_key"
    assert make_vendor().pk


# --- Item and allocation ----------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-19", scope="infrastructure")
@pytest.mark.parametrize(
    "override",
    [
        {"category": "TOY"},
        {"stock_scope": "GLOBAL"},
        {"ref": "IT-123"},
        {"price_coins": 0},
        {"price_coins": 1_000_001},
        {"low_stock_threshold": -1},
        {"low_stock_threshold": 100_001},
        {"description": "x" * 2001},
        {"name": " "},
        {"version": 0},
    ],
)
def test_the_item_shape_check_refuses(override):
    assert refusal(lambda: make_item(**override)) == "redemption_item_shape"
    assert make_item().pk


@pytest.mark.srs("FR-RDM-20", "FR-RDM-21", "FR-DATA-13", scope="infrastructure")
@pytest.mark.parametrize(
    "override",
    [
        {"stock_remaining": -1, "stock_total": 9},  # negative free stock: oversell is impossible
        {"stock_total": 11},  # total must equal remaining + reserved + dispensed
        {"reserved": 1},
        {"dispensed": 2},
        {"stock_total": 1_000_001, "stock_remaining": 1_000_001},
    ],
)
def test_the_item_stock_identity_refuses_an_impossible_counter_state(override):
    assert refusal(lambda: make_item(**override)) == "redemption_item_stock_identity"
    assert make_item(stock_total=10, stock_remaining=6, reserved=1, dispensed=3).pk


@pytest.mark.srs("FR-RDM-18", "FR-RDM-21", scope="infrastructure")
def test_allocation_counters_follow_the_same_identity_and_a_shared_item_has_none():
    vendor = make_vendor()
    shared = make_item("PLATFORM")
    per_vendor = make_item("PER_VENDOR")
    other = make_vendor()
    assert refusal(lambda: make_allocation(shared, vendor, stock_total=1, stock_remaining=1)) == (
        "redemption_allocation_shared_empty"
    )
    assert refusal(lambda: make_allocation(shared, vendor, reserved=1)) == (
        "redemption_allocation_shared_empty"
    )
    assert refusal(lambda: make_allocation(per_vendor, vendor, stock_remaining=-1, stock_total=4)) == (
        "redemption_allocation_stock_identity"
    )
    assert refusal(lambda: make_allocation(per_vendor, vendor, stock_total=9)) == (
        "redemption_allocation_stock_identity"
    )
    assert make_allocation(per_vendor, vendor).pk
    assert refusal(lambda: make_allocation(per_vendor, vendor)) == "redemption_allocation_pair_key"
    assert make_allocation(shared, other).pk and make_allocation(shared, vendor).pk


# --- Redemption -------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-16", scope="infrastructure")
def test_the_state_shape_has_one_branch_per_state_and_every_null_variant_is_refused():
    world = make_world()
    shape = "redemption_state_shape"

    def planted(**override):
        return lambda: Redemption.objects.create(**clone_values(world, **override))

    assert refusal(planted(state="DONE")) == shape
    assert refusal(planted(state="pending")) == shape
    # PENDING sets no resolution column.
    assert refusal(planted(debit_entry_id=1)) == shape
    assert refusal(planted(confirm_key="abcdefgh")) == shape
    assert refusal(planted(expired_at="2026-12-11T00:00:00Z")) == shape
    # CONFIRMED: every one of its columns, none of the other branches', and a known method.
    confirmed = {
        "state": "CONFIRMED",
        "debit_entry_id": 1,
        "settlement_entry_id": 2,
        "confirmed_by_id": world.vendor.account_id,
        "operator_account_id": world.vendor.account_id,
        "confirm_method": "CODE",
        "confirm_key": "abcdefgh",
        "confirmed_at": "2026-12-11T00:00:00Z",
    }
    for missing in confirmed:
        if missing in ("state", "operator_account_id"):
            continue
        variant = {k: v for k, v in confirmed.items() if k != missing}
        assert refusal(planted(**variant)) == shape, missing
    assert (
        refusal(planted(**{k: v for k, v in confirmed.items() if k != "operator_account_id"}))
        == "redemption_operator_required"
    )
    assert refusal(planted(**{**confirmed, "confirm_method": "QR"})) == shape
    assert refusal(planted(**{**confirmed, "confirm_method": None})) == shape
    assert refusal(planted(**{**confirmed, "return_entry_id": 3})) == shape
    assert refusal(planted(**{**confirmed, "cancelled_at": "2026-12-11T00:00:00Z"})) == shape
    # CANCELLED and EXPIRED: a return entry and exactly their own timestamp, nothing else.
    for state, own, other in (
        ("CANCELLED", "cancelled_at", "expired_at"),
        ("EXPIRED", "expired_at", "cancelled_at"),
    ):
        base = {"state": state, "return_entry_id": 3, own: "2026-12-11T00:00:00Z"}
        assert refusal(planted(**{k: v for k, v in base.items() if k != "return_entry_id"})) == shape
        assert refusal(planted(**{k: v for k, v in base.items() if k != own})) == shape
        assert refusal(planted(**{**base, other: "2026-12-11T00:00:00Z"})) == shape
        assert refusal(planted(**{**base, "debit_entry_id": 1})) == shape
        assert refusal(planted(**{**base, "confirm_method": "CODE"})) == shape
    assert _count(Redemption) == 1


@pytest.mark.srs("FR-RDM-12b", "FR-API-6", scope="infrastructure")
@pytest.mark.parametrize(
    "override",
    [
        {"ref": "RD-1"},
        {"ref": "VN-00000000"},
        {"code": "ABCDE"},
        {"code": "ABCDEI"},  # I is not a Crockford character
        {"code": "abcdef"},
        {"start_key": "short"},
        {"start_key": "bad key with spaces"},
        {"start_hash": "G" * 64},
        {"start_hash": "0" * 63},
        {"price_coins": 0},
        {"price_coins": 1_000_001},
        {"confirm_key": "bad key"},
        {"operator_account_id": 1},  # an operator only ever appears on a CONFIRMED redemption (4.12b)
    ],
)
def test_the_redemption_formats_check_refuses(override):
    world = make_world()
    assert (
        refusal(lambda: Redemption.objects.create(**clone_values(world, **override))) == "redemption_formats"
    )


@pytest.mark.srs("FR-RDM-12b", "FR-RDM-16", scope="infrastructure")
def test_the_redemption_keys_never_repeat_a_code_a_ref_a_hold_or_a_start_key():
    world = make_world()
    r = world.redemption
    other = make_world()
    assert (
        refusal(lambda: Redemption.objects.create(**clone_values(other, code=r.code)))
        == "redemption_code_key"
    )
    assert (
        refusal(lambda: Redemption.objects.create(**clone_values(other, ref=r.ref))) == "redemption_ref_key"
    )
    assert refusal(lambda: Redemption.objects.create(**clone_values(world))) == "redemption_hold_key"
    # The same participant cannot start twice with one key (RD-11); another participant can.
    assert refusal(lambda: Redemption.objects.create(**fresh_values(world, start_key=r.start_key))) == (
        "redemption_start_key"
    )
    assert Redemption.objects.create(**fresh_values(world)).pk
    assert Redemption.objects.create(**fresh_values(other, start_key=r.start_key)).pk


@pytest.mark.srs("FR-RDM-16", scope="infrastructure")
def test_a_resolution_entry_can_be_linked_to_only_one_redemption():
    """`redemption_debit_once`, `_settlement_once` and `_return_once` are partial unique indexes."""
    a, b = make_world(), make_world()
    entries = resolve_in_ledger(a, settle=True)
    Redemption.objects.filter(pk=a.redemption.pk).update(
        state="CONFIRMED",
        debit_entry_id=entries["debit"],
        settlement_entry_id=entries["settlement"],
        confirmed_by_id=a.vendor.account_id,
        operator_account_id=a.vendor.account_id,
        confirm_method="CODE",
        confirm_key=new_key(),
        confirmed_at="2026-12-11T00:00:00Z",
    )
    confirmed = {
        "state": "CONFIRMED",
        "confirmed_by_id": b.vendor.account_id,
        "operator_account_id": b.vendor.account_id,
        "confirm_method": "SELECTION",
        "confirm_key": new_key(),
        "confirmed_at": "2026-12-11T00:00:00Z",
    }
    # The key reuse is the failure under test; the composite key to the entry's owner is a second, later one.
    assert (
        refusal(
            lambda: Redemption.objects.filter(pk=b.redemption.pk).update(
                **confirmed, debit_entry_id=entries["debit"], settlement_entry_id=entries["settlement"]
            )
        )
        == "redemption_debit_once"
    )


@pytest.mark.srs("FR-RDM-13", "FR-RDM-16", scope="infrastructure")
def test_the_confirm_key_is_unique_per_stall_only():
    a = make_world()
    key = new_key()
    resolved = resolve_in_ledger(a, settle=True)
    Redemption.objects.filter(pk=a.redemption.pk).update(
        state="CONFIRMED",
        debit_entry_id=resolved["debit"],
        settlement_entry_id=resolved["settlement"],
        confirmed_by_id=a.vendor.account_id,
        operator_account_id=a.vendor.account_id,
        confirm_method="CODE",
        confirm_key=key,
        confirmed_at="2026-12-11T00:00:00Z",
    )
    row = Redemption.objects.get(pk=a.redemption.pk)
    assert refusal(
        lambda: Redemption.objects.create(**clone_values(a, state="PENDING", confirm_key=key))
    ) == ("redemption_state_shape")
    assert row.state == "CONFIRMED"


@pytest.mark.srs("FR-RDM-16", "FR-DATA-13", scope="infrastructure")
def test_the_resolution_update_is_a_non_key_update_so_it_stays_for_no_key_update():
    """4.4b M-1 pre-empted: no resolution column belongs to a non-partial unique index, so the confirm and
    cancel UPDATE never changes a key column. (PostgreSQL treats the columns of non-partial unique indexes as
    key columns, and a key update takes FOR UPDATE, which would wait behind a KEY SHARE holder.)"""
    resolution = {
        "state",
        "debit_entry_id",
        "settlement_entry_id",
        "return_entry_id",
        "confirmed_by_id",
        "confirm_method",
        "confirm_key",
        "confirmed_at",
        "cancelled_at",
        "expired_at",
        "operator_account_id",
        "updated_at",
    }
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT a.attname, i.indisunique, i.indpred IS NOT NULL
              FROM pg_index i
              JOIN pg_class c ON c.oid = i.indrelid
              JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = ANY (i.indkey)
             WHERE c.relname = 'redemption_redemption'
            """
        )
        rows = cursor.fetchall()
    key_columns = {name for name, unique, partial in rows if unique and not partial}
    partial_columns = {name for name, unique, partial in rows if unique and partial}
    assert not key_columns & resolution
    assert {"debit_entry_id", "settlement_entry_id", "return_entry_id", "confirm_key"} <= partial_columns


# --- Stock movement ---------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-22", scope="infrastructure")
def test_the_movement_effects_check_gives_each_kind_exactly_its_counter_changes():
    item = make_item()
    bad = {
        "RESTOCK": {"d_remaining": 2},
        "WRITE_OFF": {"kind": "WRITE_OFF", "d_total": 3, "d_remaining": 3},
        "CORRECTION": {"kind": "CORRECTION", "direction": None},
        "RESERVE": {"kind": "RESERVE", "quantity": 1, "d_total": 0, "d_remaining": 1, "d_reserved": -1},
        "RETURN": {"kind": "RETURN", "quantity": 1, "d_total": 0, "d_remaining": -1, "d_reserved": 1},
        "DISPENSE": {"kind": "DISPENSE", "quantity": 1, "d_total": 0, "d_remaining": 0, "d_reserved": 1},
        "UNKNOWN": {"kind": "SHRINK"},
        "RESTOCK_DIRECTION": {"direction": "UP"},
        "CORRECTION_SIGN": {"kind": "CORRECTION", "direction": "DOWN"},
        "RESTOCK_RESERVED": {"d_reserved": 1},
    }
    for name, override in bad.items():
        assert refusal(lambda o=override: make_movement(item, **o)) == "redemption_movement_effects", name
    assert make_movement(item).pk
    assert make_movement(item, kind="WRITE_OFF", d_total=-3, d_remaining=-3).pk
    assert make_movement(item, kind="CORRECTION", direction="UP").pk
    assert make_movement(item, kind="CORRECTION", direction="DOWN", d_total=-3, d_remaining=-3).pk


@pytest.mark.srs("FR-RDM-22", "FR-RBAC-4", scope="infrastructure")
def test_the_movement_shape_check_demands_a_reason_an_actor_and_a_key_for_adjustments():
    world = make_world()
    item = world.item
    shape = "redemption_movement_shape"
    reserve = {
        "kind": "RESERVE",
        "quantity": 1,
        "d_total": 0,
        "d_remaining": -1,
        "d_reserved": 1,
        "redemption": world.redemption,
        "vendor": world.vendor,
        "reason": "",
        "actor_type": "PARTICIPANT",
        "actor": world.participant,
        "request_key": None,
        "request_hash": None,
    }
    for name, override in {
        "reason_empty": {"reason": " "},
        "actor_not_staff": {"actor_type": "PARTICIPANT"},
        "actor_system_with_id": {"actor_type": "SYSTEM"},
        "no_key": {"request_key": None},
        "no_hash": {"request_hash": None},
        "bad_key": {"request_key": "x"},
        "bad_hash": {"request_hash": "Z" * 64},
        "scope_unknown": {"item_scope": "SHARED"},
        "scope_pool_without_allocation": {"item_scope": "PER_VENDOR"},
        "quantity_zero": {"quantity": 0, "d_total": 0, "d_remaining": 0},
        "quantity_huge": {"quantity": 100_001, "d_total": 100_001, "d_remaining": 100_001},
        "reason_long": {"reason": "x" * 2001},
        "bad_ref": {"ref": "MV-1"},
        "redemption_on_adjustment": {"redemption": world.redemption, "vendor": world.vendor},
        "reserve_without_redemption": {**reserve, "redemption": None},
        "reserve_without_vendor": {**reserve, "vendor": None},
        "reserve_actor_system_with_id": {**reserve, "actor_type": "SYSTEM"},
    }.items():
        assert refusal(lambda o=override: make_movement(item, **o)) == shape, name
    # A SYSTEM actor has no id; a participant's reserve carries no reason or key.
    assert make_movement(item, **{**reserve, "actor_type": "SYSTEM", "actor": None}).pk
    assert StockMovement.objects.filter(kind="RESERVE").count() == 1


@pytest.mark.srs("FR-RDM-16", "FR-RDM-22", scope="infrastructure")
def test_one_reserve_at_most_one_resolution_and_one_request_key_per_actor():
    world = make_world()
    item = world.item
    kwargs = {
        "redemption": world.redemption,
        "vendor": world.vendor,
        "actor_type": "SYSTEM",
        "actor": None,
        "reason": "",
        "request_key": None,
        "request_hash": None,
    }
    reserve = {**kwargs, "kind": "RESERVE", "quantity": 1, "d_total": 0, "d_remaining": -1, "d_reserved": 1}
    ret = {**kwargs, "kind": "RETURN", "quantity": 1, "d_total": 0, "d_remaining": 1, "d_reserved": -1}
    dispense = {
        **kwargs,
        "kind": "DISPENSE",
        "quantity": 1,
        "d_total": 0,
        "d_remaining": 0,
        "d_reserved": -1,
        "d_dispensed": 1,
    }
    assert make_movement(item, **reserve).pk
    assert refusal(lambda: make_movement(item, **reserve)) == "redemption_movement_one_reserve"
    assert make_movement(item, **dispense).pk
    assert refusal(lambda: make_movement(item, **ret)) == "redemption_movement_one_resolution"
    assert refusal(lambda: make_movement(item, **dispense)) == "redemption_movement_one_resolution"
    # Adjustments: a request key is unique per actor, whatever the item.
    first = make_movement(item)
    assert refusal(lambda: make_movement(make_item(), request_key=first.request_key, actor=first.actor)) == (
        "redemption_movement_request"
    )
    assert make_movement(
        make_item(),
        request_key=first.request_key,
        actor=world.item.created_by.__class__.objects.exclude(pk=first.actor_id).first(),
    ).pk
