"""Stalls, items, assignments, adjustments and the stock view through the staff routes (4.12a plan
sections 6, 8, 9, 10; AT-RDM-08, 12, 15; FR-RDM-1 to 4, 6, 10, 18 to 24; adoption M-5).

Each test asserts the code, the field and what was (not) written."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.redemption import verify
from apps.redemption.models import Allocation, InventoryItem, StockMovement, Vendor
from tests.ledger.helpers import make_participant, make_staff
from tests.redemption.world import http as client_of
from tests.redemption.world import (
    make_scene,
    make_vendor,
    new_key,
    send,
    start_via_api,
)

pytestmark = pytest.mark.django_db

VENDOR_KEYS = {
    "ref",
    "stall_name",
    "location",
    "operating_hours",
    "state",
    "account",
    "item_count",
    "qr_rotated_at",
    "version",
}
ITEM_KEYS = {
    "ref",
    "name",
    "description",
    "category",
    "price_coins",
    "stock_scope",
    "low_stock_threshold",
    "stock_total",
    "stock_remaining",
    "reserved",
    "dispensed",
    "vendors",
    "archived",
    "version",
}


def _error(response, status: int, code: str, field: str | None = None) -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    if field is not None:
        assert field in body["errors"], body
    return body


def _staff(role: str):
    return client_of(make_staff(role))


def _item_body(**override) -> dict:
    body = {"name": "Hoodie", "description": "Warm.", "category": "MERCHANDISE", "price_coins": 70}
    body.update(override)
    return body


def _make_item(client, **override) -> dict:
    response = send(client, "POST", "/api/admin/inventory/items", _item_body(**override))
    assert response.status_code == 201, response.content
    return response.json()["item"]


def _adjust(client, ref: str, body: dict, key: str | None = None):
    return send(client, "POST", f"/api/admin/inventory/items/{ref}/adjustments", body, key=key or new_key())


# --- Stalls -----------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-3", "FR-RDM-4", scope="infrastructure")
def test_an_admin_creates_a_stall_for_a_vendor_account_and_nobody_else_can():
    account = make_staff(Role.VENDOR)
    body = {"account_id": account.pk, "stall_name": "Merch", "location": "Lawn", "operating_hours": "10 to 6"}
    for role in (Role.COIN_MANAGER, Role.VOLUNTEER, Role.VENDOR, Role.PARTICIPANT):
        person = make_staff(role) if role != Role.PARTICIPANT else make_participant()
        _error(send(client_of(person), "POST", "/api/admin/vendors", body), 403, "FORBIDDEN")
    assert not Vendor.objects.exists()
    admin = _staff(Role.ADMIN)
    created = send(admin, "POST", "/api/admin/vendors", body)
    assert created.status_code == 201, created.content
    vendor = created.json()["vendor"]
    assert set(vendor) == VENDOR_KEYS and vendor["state"] == "ACTIVE" and vendor["version"] == 1
    assert vendor["account"] == {"id": account.pk, "full_name": account.full_name, "state": account.state}
    assert (
        "qr_token" not in created.content.decode()
        and Vendor.objects.get(ref=vendor["ref"]).qr_token not in created.content.decode()
    )
    audit = AuditLog.objects.get(action="redemption.vendor_created")
    assert audit.target_id == vendor["ref"] and audit.metadata["account_id"] == account.pk
    _error(
        send(admin, "POST", "/api/admin/vendors", body), 409, "VALIDATION_FAILED", "account_id"
    )  # one stall each


@pytest.mark.srs("FR-RDM-3", scope="infrastructure")
def test_a_stall_needs_an_existing_vendor_account_and_valid_text():
    admin = _staff(Role.ADMIN)
    not_vendor = make_staff(Role.VOLUNTEER)
    _error(
        send(admin, "POST", "/api/admin/vendors", {"account_id": not_vendor.pk, "stall_name": "X"}),
        409,
        "VALIDATION_FAILED",
        "account_id",
    )
    _error(
        send(admin, "POST", "/api/admin/vendors", {"account_id": 99999999, "stall_name": "X"}),
        404,
        "NOT_FOUND",
        "account_id",
    )
    vendor_account = make_staff(Role.VENDOR)
    for bad in (
        {"account_id": True},
        {"account_id": "1"},
        {"account_id": vendor_account.pk, "stall_name": "   "},
        {"account_id": vendor_account.pk, "stall_name": "x\x00y"},
        {"account_id": vendor_account.pk, "stall_name": "ok", "extra": 1},
        {"account_id": vendor_account.pk, "stall_name": "ok", "location": "x" * 201},
    ):
        _error(send(admin, "POST", "/api/admin/vendors", bad), 400, "VALIDATION_FAILED")
    assert not Vendor.objects.exists()


@pytest.mark.srs("FR-RDM-3", "FR-RDM-6", scope="infrastructure")
def test_edit_uses_the_version_and_the_list_and_detail_are_readable_by_a_coin_manager():
    admin = _staff(Role.ADMIN)
    vendor = make_vendor()
    ref = vendor.ref
    patch = send(admin, "PATCH", f"/api/admin/vendors/{ref}", {"stall_name": "Renamed", "version": 1})
    assert patch.status_code == 200, patch.content
    assert patch.json()["vendor"]["stall_name"] == "Renamed" and patch.json()["vendor"]["version"] == 2
    _error(
        send(admin, "PATCH", f"/api/admin/vendors/{ref}", {"stall_name": "Again", "version": 1}),
        409,
        "VALIDATION_FAILED",
        "version",
    )
    _error(
        send(admin, "PATCH", f"/api/admin/vendors/{ref}", {"stall_name": "Again"}),
        400,
        "VALIDATION_FAILED",
        "version",
    )
    manager = _staff(Role.COIN_MANAGER)
    _error(
        send(manager, "PATCH", f"/api/admin/vendors/{ref}", {"stall_name": "Nope", "version": 2}),
        403,
        "FORBIDDEN",
    )
    listing = send(manager, "GET", "/api/admin/vendors?page_size=100")
    assert listing.status_code == 200 and listing.json()["count"] == 1
    assert set(listing.json()["results"][0]) == VENDOR_KEYS
    assert send(manager, "GET", f"/api/admin/vendors/{ref}").json()["vendor"]["ref"] == ref
    _error(send(manager, "GET", "/api/admin/vendors/VN-00000000"), 404, "NOT_FOUND")
    _error(send(manager, "GET", "/api/admin/vendors?state=GONE"), 400, "VALIDATION_FAILED", "state")


@pytest.mark.srs("FR-RDM-6", "FR-RDM-10", scope="infrastructure")
def test_suspend_reinstate_and_rotate_each_need_a_reason_and_are_audited():
    admin = _staff(Role.ADMIN)
    ref = make_vendor().ref
    for url, body in (
        (f"/api/admin/vendors/{ref}/state", {"state": "SUSPENDED"}),
        (f"/api/admin/vendors/{ref}/qr/rotate", {}),
    ):
        _error(send(admin, "POST", url, body), 400, "VALIDATION_FAILED", "reason")
    _error(
        send(admin, "POST", f"/api/admin/vendors/{ref}/state", {"state": "GONE", "reason": "x"}),
        400,
        "VALIDATION_FAILED",
        "state",
    )
    suspended = send(
        admin, "POST", f"/api/admin/vendors/{ref}/state", {"state": "SUSPENDED", "reason": "Away"}
    )
    assert suspended.status_code == 200 and suspended.json()["vendor"]["state"] == "SUSPENDED"
    _error(
        send(admin, "POST", f"/api/admin/vendors/{ref}/state", {"state": "SUSPENDED", "reason": "Again"}),
        409,
        "VALIDATION_FAILED",
        "state",
    )
    assert (
        send(
            admin, "POST", f"/api/admin/vendors/{ref}/state", {"state": "ACTIVE", "reason": "Back"}
        ).status_code
        == 200
    )
    before = Vendor.objects.get(ref=ref).qr_token
    assert (
        send(admin, "POST", f"/api/admin/vendors/{ref}/qr/rotate", {"reason": "Lost sticker"}).status_code
        == 200
    )
    assert Vendor.objects.get(ref=ref).qr_token != before
    actions = sorted(
        AuditLog.objects.filter(action__startswith="redemption.vendor_").values_list("action", flat=True)
    )
    assert actions == ["redemption.vendor_reinstated", "redemption.vendor_suspended"]
    assert all(
        a.reason
        for a in AuditLog.objects.filter(action__in=["redemption.vendor_suspended", "redemption.qr_rotated"])
    )


# --- Items ------------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-19")
@pytest.mark.srs("FR-RDM-1", scope="infrastructure")
def test_an_item_has_the_four_categories_and_the_fr_rdm_19_fields():
    manager = _staff(Role.COIN_MANAGER)
    for category in ("MERCHANDISE", "SWAG", "FOOD_COUPON", "OTHER"):
        item = _make_item(manager, category=category)
        assert set(item) == ITEM_KEYS and item["category"] == category
        assert (item["stock_scope"], item["low_stock_threshold"], item["version"]) == ("PLATFORM", 5, 1)
        assert (item["stock_total"], item["stock_remaining"], item["archived"], item["vendors"]) == (
            0,
            0,
            False,
            [],
        )
    for bad in (
        {"category": "TOY"},
        {"price_coins": 0},
        {"price_coins": True},
        {"price_coins": 1_000_001},
        {"name": ""},
        {"name": "x\x00"},
        {"description": "x" * 2001},
        {"unknown": 1},
    ):
        _error(
            send(manager, "POST", "/api/admin/inventory/items", _item_body(**bad)), 400, "VALIDATION_FAILED"
        )
    assert InventoryItem.objects.count() == 4
    assert AuditLog.objects.filter(action="redemption.item_created").count() == 4


@pytest.mark.srs("FR-RDM-23", "FR-RDM-24", scope="infrastructure")
def test_scope_and_threshold_are_admin_only_and_a_coin_manager_sending_them_is_403():
    manager, admin = _staff(Role.COIN_MANAGER), _staff(Role.ADMIN)
    _error(
        send(manager, "POST", "/api/admin/inventory/items", _item_body(stock_scope="PER_VENDOR")),
        403,
        "FORBIDDEN",
        "stock_scope",
    )
    _error(
        send(manager, "POST", "/api/admin/inventory/items", _item_body(low_stock_threshold=9)),
        403,
        "FORBIDDEN",
        "low_stock_threshold",
    )
    item = _make_item(admin, stock_scope="PER_VENDOR", low_stock_threshold=2)
    assert (item["stock_scope"], item["low_stock_threshold"]) == ("PER_VENDOR", 2)
    _error(
        send(
            manager,
            "PATCH",
            f"/api/admin/inventory/items/{item['ref']}",
            {"low_stock_threshold": 3, "version": 1},
        ),
        403,
        "FORBIDDEN",
        "low_stock_threshold",
    )
    ok = send(
        manager, "PATCH", f"/api/admin/inventory/items/{item['ref']}", {"price_coins": 80, "version": 1}
    )
    assert (
        ok.status_code == 200 and ok.json()["item"]["price_coins"] == 80 and ok.json()["item"]["version"] == 2
    )
    _error(
        send(
            manager, "PATCH", f"/api/admin/inventory/items/{item['ref']}", {"price_coins": 90, "version": 1}
        ),
        409,
        "VALIDATION_FAILED",
        "version",
    )
    _error(send(_staff(Role.VENDOR), "GET", "/api/admin/inventory/items"), 403, "FORBIDDEN")


@pytest.mark.srs("FR-RDM-18", "FR-RDM-23", scope="infrastructure")
def test_the_scope_changes_only_before_the_first_movement():
    admin = _staff(Role.ADMIN)
    item = _make_item(admin)
    ref = item["ref"]
    changed = send(
        admin, "PATCH", f"/api/admin/inventory/items/{ref}", {"stock_scope": "PER_VENDOR", "version": 1}
    )
    assert changed.status_code == 200 and changed.json()["item"]["stock_scope"] == "PER_VENDOR"
    send(admin, "PATCH", f"/api/admin/inventory/items/{ref}", {"stock_scope": "PLATFORM", "version": 2})
    assert _adjust(admin, ref, {"kind": "RESTOCK", "quantity": 3, "reason": "Delivery"}).status_code == 201
    _error(
        send(
            admin, "PATCH", f"/api/admin/inventory/items/{ref}", {"stock_scope": "PER_VENDOR", "version": 3}
        ),
        409,
        "VALIDATION_FAILED",
        "stock_scope",
    )
    assert InventoryItem.objects.get(ref=ref).stock_scope == "PLATFORM"


@pytest.mark.srs("FR-DATA-21", "FR-RDM-19", scope="infrastructure")
def test_archive_and_restore_need_a_reason_and_an_archived_item_is_not_offered():
    scene = make_scene()
    admin = client_of(scene.admin)
    ref = scene.item.ref
    _error(
        send(admin, "PATCH", f"/api/admin/inventory/items/{ref}", {"archived": True, "version": 1}),
        400,
        "VALIDATION_FAILED",
        "reason",
    )
    done = send(
        admin,
        "PATCH",
        f"/api/admin/inventory/items/{ref}",
        {"archived": True, "reason": "Sold out for good", "version": 1},
    )
    assert done.status_code == 200 and done.json()["item"]["archived"] is True
    client = client_of(scene.participant)
    offered = send(client, "POST", "/api/redemptions/scan", {"token": scene.payload}).json()["items"]
    assert offered == []
    _error(start_via_api(client, scene), 404, "NOT_FOUND", "item")
    assert (
        send(
            admin,
            "PATCH",
            f"/api/admin/inventory/items/{ref}",
            {"archived": False, "reason": "Restocked", "version": 2},
        ).status_code
        == 200
    )
    assert start_via_api(client, scene).status_code == 201


@pytest.mark.srs("FR-RDM-23", scope="infrastructure")
def test_assignments_are_admin_only_and_an_unassigned_stall_no_longer_offers_the_item():
    scene = make_scene()
    other = make_vendor()
    admin = client_of(scene.admin)
    url = f"/api/admin/inventory/items/{scene.item.ref}/vendors"
    _error(send(_staff(Role.COIN_MANAGER), "PUT", url, {"vendors": []}), 403, "FORBIDDEN")
    _error(send(admin, "PUT", url, {"vendors": ["VN-00000000"]}), 400, "VALIDATION_FAILED", "vendors")
    _error(send(admin, "PUT", url, {"vendors": "x"}), 400, "VALIDATION_FAILED", "vendors")
    _error(
        send(admin, "PUT", url, {"vendors": [scene.vendor.ref]}), 409, "VALIDATION_FAILED", "vendors"
    )  # nothing changes
    done = send(admin, "PUT", url, {"vendors": [scene.vendor.ref, other.ref], "reason": "Second stall"})
    assert done.status_code == 200, done.content
    assert [v["ref"] for v in done.json()["item"]["vendors"]] == sorted([scene.vendor.ref, other.ref])
    gone = send(admin, "PUT", url, {"vendors": [other.ref]})
    assert gone.status_code == 200
    assert not Allocation.objects.get(item_id=scene.item.pk, vendor_id=scene.vendor.pk).active
    _error(start_via_api(client_of(scene.participant), scene), 404, "NOT_FOUND", "item")
    audit = AuditLog.objects.filter(action="redemption.item_vendors_changed").order_by("created_at")
    assert [a.metadata for a in audit][-1] == {"added": [], "removed": [scene.vendor.ref]}


# --- Adjustments ------------------------------------------------------------------------------------------


@pytest.mark.srs("AT-RDM-12", "FR-RDM-22", "FR-RDM-18")
@pytest.mark.srs("FR-RBAC-4", scope="infrastructure")
def test_a_coin_manager_restocks_writes_off_and_corrects_each_with_a_reason_and_audit():
    manager = _staff(Role.COIN_MANAGER)
    item = _make_item(manager)
    ref = item["ref"]
    restock = _adjust(manager, ref, {"kind": "RESTOCK", "quantity": 10, "reason": "Delivery"})
    assert restock.status_code == 201, restock.content
    body = restock.json()
    assert body["replayed"] is False and (body["item"]["stock_total"], body["item"]["stock_remaining"]) == (
        10,
        10,
    )
    assert set(body["movement"]) == {"ref", "kind", "direction", "quantity", "vendor", "reason", "created_at"}
    assert (
        _adjust(manager, ref, {"kind": "WRITE_OFF", "quantity": 2, "reason": "Damaged"}).json()["item"][
            "stock_remaining"
        ]
        == 8
    )
    up = _adjust(
        manager, ref, {"kind": "CORRECTION", "direction": "UP", "quantity": 1, "reason": "Miscount"}
    ).json()
    down = _adjust(
        manager, ref, {"kind": "CORRECTION", "direction": "DOWN", "quantity": 3, "reason": "Miscount"}
    ).json()
    assert (up["movement"]["direction"], down["movement"]["direction"]) == ("UP", "DOWN")
    assert (down["item"]["stock_total"], down["item"]["stock_remaining"]) == (6, 6)
    audit = AuditLog.objects.filter(action="redemption.stock_adjusted").order_by("created_at")
    assert audit.count() == 4
    last = list(audit)[-1]
    assert (
        last.reason == "Miscount"
        and last.actor_id == AuditLog.objects.get(action="redemption.item_created").actor_id
    )
    assert last.metadata["before"]["stock_remaining"] == 9 and last.metadata["after"]["stock_remaining"] == 6
    listing = send(manager, "GET", f"/api/admin/inventory/items/{ref}/adjustments").json()
    assert listing["count"] == 4 and set(listing["results"][0]) == {
        "ref",
        "kind",
        "direction",
        "quantity",
        "vendor",
        "reason",
        "created_at",
    }
    assert verify.problems() == []
    # FR-RDM-22 names the Admin too
    boss = _staff(Role.ADMIN)
    by_admin = _adjust(boss, ref, {"kind": "RESTOCK", "quantity": 1, "reason": "Admin delivery"})
    assert by_admin.status_code == 201, by_admin.content
    assert AuditLog.objects.filter(action="redemption.stock_adjusted", reason="Admin delivery").count() == 1


@pytest.mark.srs("AT-RDM-12")
@pytest.mark.srs("FR-RDM-22", scope="infrastructure")
def test_an_adjustment_needs_a_reason_a_valid_shape_and_cannot_remove_more_than_the_free_units():
    manager = _staff(Role.COIN_MANAGER)
    ref = _make_item(manager)["ref"]
    assert _adjust(manager, ref, {"kind": "RESTOCK", "quantity": 4, "reason": "Delivery"}).status_code == 201
    for bad, field in (
        ({"kind": "RESTOCK", "quantity": 1}, "reason"),
        ({"kind": "RESTOCK", "quantity": 1, "reason": "  "}, "reason"),
        ({"kind": "RESTOCK", "quantity": 0, "reason": "x"}, "quantity"),
        ({"kind": "RESTOCK", "quantity": True, "reason": "x"}, "quantity"),
        ({"kind": "RESTOCK", "quantity": 100_001, "reason": "x"}, "quantity"),
        ({"kind": "SHRINK", "quantity": 1, "reason": "x"}, "kind"),
        ({"kind": "CORRECTION", "quantity": 1, "reason": "x"}, "direction"),
        ({"kind": "RESTOCK", "quantity": 1, "direction": "UP", "reason": "x"}, "direction"),
        ({"kind": "RESTOCK", "quantity": 1, "reason": "bad\x00"}, "reason"),
        ({"kind": "RESTOCK", "quantity": 1, "reason": "x", "vendor": "VN-00000000"}, "vendor"),
        ({"kind": "RESTOCK", "quantity": 1, "reason": "x", "surprise": 1}, "surprise"),
    ):
        _error(_adjust(manager, ref, bad), 400, "VALIDATION_FAILED", field)
    over = _error(
        _adjust(manager, ref, {"kind": "WRITE_OFF", "quantity": 5, "reason": "Damaged"}),
        409,
        "VALIDATION_FAILED",
        "quantity",
    )
    assert "4" in over["errors"]["quantity"]
    _error(
        send(
            manager,
            "POST",
            f"/api/admin/inventory/items/{ref}/adjustments",
            {"kind": "RESTOCK", "quantity": 1, "reason": "x"},
        ),
        400,
        "VALIDATION_FAILED",
        "idempotency_key",
    )
    _error(
        _adjust(manager, "IT-00000000", {"kind": "RESTOCK", "quantity": 1, "reason": "x"}), 404, "NOT_FOUND"
    )
    assert StockMovement.objects.count() == 1


@pytest.mark.srs("FR-RDM-22", "FR-API-6", scope="infrastructure")
def test_an_adjustment_key_replays_the_original_and_another_body_conflicts():
    manager = _staff(Role.COIN_MANAGER)
    ref = _make_item(manager)["ref"]
    key, body = new_key(), {"kind": "RESTOCK", "quantity": 5, "reason": "Delivery"}
    first, again = _adjust(manager, ref, body, key), _adjust(manager, ref, body, key)
    assert (first.status_code, again.status_code) == (201, 200)
    assert (
        again.json()["replayed"] is True
        and again.json()["movement"]["ref"] == first.json()["movement"]["ref"]
    )
    assert InventoryItem.objects.get(ref=ref).stock_total == 5 and StockMovement.objects.count() == 1
    _error(_adjust(manager, ref, {**body, "quantity": 6}, key), 409, "VALIDATION_FAILED", "idempotency_key")
    assert StockMovement.objects.count() == 1


# --- PER_VENDOR stock (RD-4; AT-RDM-08) -------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-18", "FR-RDM-20", "FR-RDM-23", scope="infrastructure")
def test_per_vendor_stock_is_counted_per_stall_and_another_stalls_stock_does_not_help():
    scene = make_scene(scope="PER_VENDOR", stock=2)
    other = make_vendor()
    admin = client_of(scene.admin)
    assert (
        send(
            admin,
            "PUT",
            f"/api/admin/inventory/items/{scene.item.ref}/vendors",
            {"vendors": [scene.vendor.ref, other.ref]},
        ).status_code
        == 200
    )
    scene.stock(9, vendor=other)  # the other stall holds plenty
    client = client_of(scene.participant)
    pool = Allocation.objects.get(item_id=scene.item.pk, vendor_id=scene.vendor.pk)
    assert (pool.stock_total, pool.stock_remaining) == (2, 2)
    assert start_via_api(client, scene).status_code == 201 and start_via_api(client, scene).status_code == 201
    _error(start_via_api(client, scene), 409, "OUT_OF_STOCK", "item")
    pool = Allocation.objects.get(pk=pool.pk)
    assert (pool.stock_remaining, pool.reserved) == (0, 2)
    item = InventoryItem.objects.get(pk=scene.item.pk)
    assert (item.stock_total, item.stock_remaining, item.reserved) == (11, 9, 2)
    assert Allocation.objects.get(item_id=scene.item.pk, vendor_id=other.pk).stock_remaining == 9
    assert verify.problems() == []
    _error(
        _adjust(admin, scene.item.ref, {"kind": "RESTOCK", "quantity": 1, "reason": "x"}),
        400,
        "VALIDATION_FAILED",
        "vendor",
    )
    removal = send(
        admin, "PUT", f"/api/admin/inventory/items/{scene.item.ref}/vendors", {"vendors": [other.ref]}
    )
    _error(removal, 409, "VALIDATION_FAILED", "vendors")  # the stall still holds stock


# --- The stock view ---------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-24", scope="infrastructure")
def test_the_stock_view_flags_low_and_out_per_pool_with_a_summary_and_filters():
    admin = _staff(Role.ADMIN)
    low = _make_item(admin, name="Low", low_stock_threshold=5)
    out = _make_item(admin, name="Out", category="SWAG")
    fine = _make_item(admin, name="Fine", low_stock_threshold=1)
    for ref, quantity in ((low["ref"], 3), (fine["ref"], 20)):
        assert (
            _adjust(admin, ref, {"kind": "RESTOCK", "quantity": quantity, "reason": "Delivery"}).status_code
            == 201
        )
    manager = _staff(Role.COIN_MANAGER)
    body = send(manager, "GET", "/api/admin/inventory/stock").json()
    assert body["summary"] == {"low_stock": 2, "out_of_stock": 1} and body["count"] == 3
    by_name = {row["item"]["name"]: row for row in body["results"]}
    assert (
        by_name["Low"]["low_stock"],
        by_name["Low"]["out_of_stock"],
        by_name["Low"]["low_stock_threshold"],
    ) == (True, False, 5)
    assert (by_name["Out"]["low_stock"], by_name["Out"]["out_of_stock"]) == (True, True)
    assert (by_name["Fine"]["low_stock"], by_name["Fine"]["out_of_stock"]) == (False, False)
    assert set(by_name["Low"]) == {
        "item",
        "scope",
        "vendor",
        "stock_remaining",
        "reserved",
        "low_stock_threshold",
        "low_stock",
        "out_of_stock",
    }
    assert [
        r["item"]["name"]
        for r in send(manager, "GET", "/api/admin/inventory/stock?out=true").json()["results"]
    ] == ["Out"]
    assert {
        r["item"]["name"]
        for r in send(manager, "GET", "/api/admin/inventory/stock?low=true").json()["results"]
    } == {"Low", "Out"}
    assert [
        r["item"]["ref"]
        for r in send(manager, "GET", "/api/admin/inventory/stock?category=SWAG").json()["results"]
    ] == [out["ref"]]
    send(
        admin,
        "PATCH",
        f"/api/admin/inventory/items/{fine['ref']}",
        {"archived": True, "reason": "Gone", "version": 1},
    )
    assert send(manager, "GET", "/api/admin/inventory/stock").json()["count"] == 2
    assert send(manager, "GET", "/api/admin/inventory/stock?archived=true").json()["count"] == 3
    for bad in ("low=maybe", "out=1", "category=TOY", "vendor=nope", "archived=yes", "vendor=VN-1\x00"):
        _error(send(manager, "GET", "/api/admin/inventory/stock?" + bad), 400, "VALIDATION_FAILED")
    _error(send(_staff(Role.VENDOR), "GET", "/api/admin/inventory/stock"), 403, "FORBIDDEN")


@pytest.mark.srs("FR-RDM-24", scope="infrastructure")
def test_a_stall_sees_its_own_inventory_with_low_and_out_flags():
    scene = make_scene(stock=3)
    InventoryItem.objects.filter(pk=scene.item.pk).update(low_stock_threshold=5)
    rows = send(client_of(scene.vendor.account), "GET", "/api/vendor/inventory").json()["results"]
    assert rows == [
        {
            "item": {"ref": scene.item.ref, "name": scene.item.name, "category": scene.item.category},
            "scope": "PLATFORM",
            "stock_remaining": 3,
            "reserved": 0,
            "low_stock": True,
            "out_of_stock": False,
        }
    ]
