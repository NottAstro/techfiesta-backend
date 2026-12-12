"""Static guards of slice 4.10 (review M-4; TD-49 (a)): AST tests over the source, no database."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APPS = Path(__file__).resolve().parents[2] / "apps"
# 4.14a1: the two read-only report modules that sum the bonus type; they never post it.
ANALYTICS_READERS = {"analytics/reports/circulation.py", "analytics/reports/dashboard.py"}


def _modules():
    for path in sorted(APPS.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        yield path, ast.parse(path.read_text(encoding="utf-8"))


@pytest.mark.srs("FR-PRD-16", "FR-LDG-1", scope="infrastructure")
def test_only_the_settlement_module_calls_bonus_and_only_with_the_system_actor():
    """Mutation (expected, not yet run): a `.bonus(` call in `service.py` or a view fails this."""
    callers = {
        path.relative_to(APPS).as_posix()
        for path, tree in _modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "bonus"
    }
    assert callers == {"predictions/settlement.py"}
    source = (APPS / "predictions" / "settlement.py").read_text(encoding="utf-8")
    assert "Actor.system()" in source
    assert "Actor.staff" not in source and "Actor.participant" not in source


@pytest.mark.srs("FR-PRD-16", "FR-LDG-1", scope="infrastructure")
def test_no_module_outside_the_ledger_names_the_bonus_type():
    named = {
        path.relative_to(APPS).as_posix()
        for path, tree in _modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr == "PREDICTION_BONUS"
    }
    # 4.14a1: the read-only analytics reports name the type to sum it; they never post it.
    assert {p for p in named if not p.startswith(("ledger/", "analytics/"))} == set()


@pytest.mark.srs("FR-API-4", scope="infrastructure")
def test_no_prediction_service_or_view_unpacks_a_mapping_into_a_call():
    """TD-49 (a): keyword-only services, never `**` from a request."""
    for name in ("views.py", "service.py", "settlement.py", "serializers.py"):
        tree = ast.parse((APPS / "predictions" / name).read_text(encoding="utf-8"))
        starred = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and any(keyword.arg is None for keyword in node.keywords)
        ]
        # `serializers.py` and `views.py` build bodies with literals only; the one allowed `**` is none.
        assert starred == [], (name, starred)


@pytest.mark.srs("FR-PRD-3", "FR-RBAC-3", scope="infrastructure")
def test_every_prediction_view_gates_on_a_capability_before_any_lookup():
    from apps.access.capabilities import Capability
    from apps.predictions import views

    names = {
        "MarketListView": Capability.PLACE_PREDICTIONS,
        "StakeView": Capability.PLACE_PREDICTIONS,
        "MineView": Capability.PLACE_PREDICTIONS,
        "AdminMarketListView": Capability.MANAGE_PREDICTIONS,
        "AdminMarketDetailView": Capability.MANAGE_PREDICTIONS,
        "AdminMarketOpenView": Capability.MANAGE_PREDICTIONS,
        "AdminMarketCloseView": Capability.MANAGE_PREDICTIONS,
        "AdminMarketSettleView": Capability.MANAGE_PREDICTIONS,
        "AdminMarketVoidView": Capability.MANAGE_PREDICTIONS,
    }
    for name, capability in names.items():
        classes = getattr(views, name).permission_classes
        assert [getattr(c, "capability", None) for c in classes][-1] == capability, name
    stake = views.StakeView
    assert {m for m in ("put", "patch", "delete") if hasattr(stake, m)} == set()  # FR-PRD-13
