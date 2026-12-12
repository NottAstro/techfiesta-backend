"""Guards, hostile input, the fail-closed limiter and `redemption_verify` (4.12a plan sections 11, 12, 13;
RD-15, RD-23; TD-42, TD-49 (a)).

The AST guards read the source: only `apps/redemption/services/` writes the five tables, and no view unpacks
`**` into a service."""

from __future__ import annotations

import ast
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from apps.accounts.models import Role
from apps.accounts.throttles import AttemptLimiter, RateLimitStoreUnavailable
from apps.redemption import verify
from apps.redemption.models import InventoryItem, Redemption, StockMovement
from tests.ledger.helpers import make_staff
from tests.redemption.world import http, make_scene, new_key, send, start_via_api

pytestmark = pytest.mark.django_db

APPS = Path(__file__).resolve().parents[2] / "apps"
REDEMPTION = APPS / "redemption"
# 4.14a1: the two read-only report modules that name the redemption types; they never post them.
ANALYTICS_READERS = {"analytics/reports/circulation.py", "analytics/reports/dashboard.py"}
MODELS = {"Vendor", "InventoryItem", "Allocation", "Redemption", "StockMovement"}
WRITES = {"create", "update", "delete", "bulk_create", "bulk_update", "get_or_create", "update_or_create"}


def _python_files(root: Path):
    for path in sorted(root.rglob("*.py")):
        if "migrations" not in path.parts and "__pycache__" not in path.parts:
            yield path


@pytest.mark.srs("FR-RDM-16", "FR-RDM-22", scope="infrastructure")
def test_only_the_services_write_the_redemption_tables():
    offenders = []
    for path in _python_files(APPS):
        if path.is_relative_to(REDEMPTION / "services"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in WRITES
            ):
                text = ast.unparse(node.func)
                if any(f"{model}.objects" in text for model in MODELS):
                    offenders.append((path.relative_to(APPS).as_posix(), text))
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                lowered = node.value.lower()
                for verb in ("insert into", "update", "delete from", "truncate"):
                    if f"{verb} redemption_" in lowered and "migrations" not in path.parts:
                        offenders.append((path.relative_to(APPS).as_posix(), "raw SQL"))
    assert offenders == []


@pytest.mark.srs("FR-API-27", scope="infrastructure")
def test_no_view_unpacks_double_star_into_a_service():
    """TD-49 (a): a view passes named keywords, so a client field can never become a keyword argument."""
    offenders = []
    for name in ("views.py", "admin_views.py"):
        tree = ast.parse((REDEMPTION / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and any(keyword.arg is None for keyword in node.keywords):
                offenders.append((name, node.lineno))
            if isinstance(node, ast.Dict) and any(key is None for key in node.keys):
                offenders.append((name, node.lineno))
    assert offenders == []


@pytest.mark.srs("FR-API-27", scope="infrastructure")
def test_the_services_never_take_double_star_keywords():
    for path in _python_files(REDEMPTION / "services"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.args.kwarg is not None:
                raise AssertionError(f"{path.name}:{node.lineno} {node.name} takes **kwargs")


@pytest.mark.srs("FR-RDM-16", scope="infrastructure")
def test_nothing_outside_the_redemption_services_posts_its_ledger_types():
    """The redemption holds, debits and returns are posted by `redemption/services/flow.py` only."""
    offenders = []
    for path in _python_files(APPS):
        rel = path.relative_to(APPS)
        if rel.parts[0] in {
            "redemption",
            "ledger",
            "analytics",
        }:  # 4.14a1: a read-only report names the types
            continue
        text = path.read_text(encoding="utf-8")
        if "REDEMPTION_HOLD" in text or "HoldKind.REDEMPTION" in text:
            offenders.append(rel.as_posix())
    assert offenders == []


# --- Hostile input (TD-42, TD-49 (c)): never a 500 ---------------------------------------------------------

NUL = "x\x00y"


@pytest.mark.srs("FR-API-27", scope="infrastructure")
def test_a_nul_character_in_any_input_is_a_client_error_never_a_500():
    scene = make_scene()
    participant, stall = http(scene.participant), http(scene.vendor.account)
    admin = http(scene.admin)
    manager = http(make_staff(Role.COIN_MANAGER))
    cases = [
        (participant, "POST", "/api/redemptions/scan", {"token": NUL}, None),
        (participant, "POST", "/api/redemptions", {"token": scene.payload, "item": NUL}, new_key()),
        (participant, "POST", "/api/redemptions", {"token": NUL, "item": scene.item.ref}, new_key()),
        (
            participant,
            "POST",
            "/api/redemptions",
            {"token": scene.payload, "item": scene.item.ref},
            NUL + "12345678",
        ),
        (participant, "GET", "/api/redemptions/RD-%00", None, None),
        (participant, "DELETE", "/api/redemptions/RD-%00", None, None),
        (stall, "POST", "/api/vendor/redemptions/lookup", {"code": NUL}, None),
        (stall, "POST", "/api/vendor/redemptions/lookup", {"code": None}, None),
        (stall, "POST", "/api/vendor/redemptions/confirm", {"redemption": NUL}, new_key()),
        (
            stall,
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": "RD-00000000", "code": NUL},
            new_key(),
        ),
        (
            stall,
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": "RD-00000000", "code": 5},
            new_key(),
        ),
        (admin, "POST", "/api/admin/vendors", {"account_id": 1, "stall_name": NUL}, None),
        (admin, "PATCH", "/api/admin/vendors/VN-%00", {"version": 1}, None),
        (admin, "POST", f"/api/admin/vendors/{scene.vendor.ref}/state", {"state": NUL, "reason": "x"}, None),
        (admin, "POST", f"/api/admin/vendors/{scene.vendor.ref}/qr/rotate", {"reason": NUL}, None),
        (admin, "PUT", f"/api/admin/inventory/items/{scene.item.ref}/vendors", {"vendors": [NUL]}, None),
        (
            admin,
            "PUT",
            f"/api/admin/inventory/items/{scene.item.ref}/vendors",
            {"vendors": [], "reason": NUL},
            None,
        ),
        (
            manager,
            "POST",
            "/api/admin/inventory/items",
            {"name": NUL, "category": "OTHER", "price_coins": 5},
            None,
        ),
        (
            manager,
            "POST",
            "/api/admin/inventory/items",
            {"name": "a", "description": NUL, "category": "OTHER", "price_coins": 5},
            None,
        ),
        (manager, "PATCH", "/api/admin/inventory/items/IT-%00", {"version": 1, "name": "x"}, None),
        (
            manager,
            "POST",
            f"/api/admin/inventory/items/{scene.item.ref}/adjustments",
            {"kind": NUL},
            new_key(),
        ),
        (
            manager,
            "POST",
            f"/api/admin/inventory/items/{scene.item.ref}/adjustments",
            {"kind": "RESTOCK", "quantity": 1, "reason": NUL},
            new_key(),
        ),
        (manager, "GET", "/api/admin/inventory/stock?vendor=VN-%00", None, None),
        (manager, "GET", "/api/admin/inventory/stock?category=%00", None, None),
        (manager, "GET", "/api/admin/inventory/items?archived=%00", None, None),
        (manager, "GET", "/api/admin/vendors?state=%00", None, None),
    ]
    for client, method, url, body, key in cases:
        response = send(client, method, url, body, key=key)
        assert 400 <= response.status_code < 500, (method, url, response.status_code, response.content[:200])
    assert not Redemption.objects.exists()


# --- Fail-closed limits (SD-40) ----------------------------------------------------------------------------


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_an_unavailable_limiter_store_refuses_scan_and_start_with_503_and_writes_nothing(monkeypatch):
    scene = make_scene()
    client, stall = http(scene.participant), http(scene.vendor.account)  # signing in uses the limiter too

    def broken(self, key, *, timeout):
        raise RateLimitStoreUnavailable

    monkeypatch.setattr(AttemptLimiter, "_increment", broken)
    for response in (
        send(client, "POST", "/api/redemptions/scan", {"token": scene.payload}),
        start_via_api(client, scene),
    ):
        assert response.status_code == 503 and response.json()["code"] == "SERVER_ERROR"
    assert send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": "ABCDEF"}).status_code == 503
    assert not Redemption.objects.exists() and StockMovement.objects.filter(kind="RESERVE").count() == 0


# --- redemption_verify (RD-23) -----------------------------------------------------------------------------


def _verify() -> str:
    out = StringIO()
    call_command("redemption_verify", stdout=out)
    return out.getvalue()


@pytest.mark.srs("FR-RDM-22", scope="infrastructure")
def test_verify_is_clean_after_every_kind_of_operation_and_finds_a_planted_counter_mismatch():
    scene = make_scene(funds=900)
    client, stall = http(scene.participant), http(scene.vendor.account)
    refs = []
    for _ in range(3):
        refs.append(start_via_api(client, scene).json()["redemption"]["ref"])
    send(client, "DELETE", f"/api/redemptions/{refs[0]}")
    send(stall, "POST", "/api/vendor/redemptions/confirm", {"redemption": refs[1]}, key=new_key())
    assert verify.problems() == []
    assert "redemption_verify: OK" in _verify()
    InventoryItem.objects.filter(pk=scene.item.pk).update(stock_total=11, stock_remaining=9)  # a cache drift
    found = verify.problems()
    assert any("counters differ" in problem for problem in found)
    with pytest.raises(CommandError, match="problem"):
        _verify()
