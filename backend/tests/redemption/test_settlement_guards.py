"""Static guards for the 4.12b1 modules (4.12b1 plan section 6; TD-49 (a))."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import apps.redemption as app

ROOT = Path(app.__file__).parent
# `dict.update` is not a database write, so `update` is checked on the source text below instead.
WRITES = {"create", "bulk_create", "delete", "save", "get_or_create", "update_or_create"}


@pytest.mark.srs("FR-RDM-26", scope="infrastructure")
def test_the_settlement_views_use_no_double_star_unpacking():
    tree = ast.parse((ROOT / "settlement_views.py").read_text(encoding="utf-8"))
    stars = [n for n in ast.walk(tree) if isinstance(n, ast.keyword) and n.arg is None]
    assert stars == []


@pytest.mark.srs("FR-RDM-27", scope="infrastructure")
def test_the_settlement_service_writes_nothing_but_its_audit_rows():
    tree = ast.parse((ROOT / "services" / "settlement.py").read_text(encoding="utf-8"))
    calls = {
        n.func.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in WRITES
    }
    assert calls == set()
    source = (ROOT / "services" / "settlement.py").read_text(encoding="utf-8")
    assert ".objects.update" not in source and "QuerySet.update" not in source
    assert "update_fields" not in source


@pytest.mark.srs("FR-RDM-26", scope="infrastructure")
def test_the_vendor_view_takes_its_stall_from_the_session_only():
    source = (ROOT / "settlement_views.py").read_text(encoding="utf-8")
    vendor_class = source.split("class VendorSettlementView")[1].split("class AdminSettlementView")[0]
    assert "query_params" not in vendor_class and "request.data" not in vendor_class
