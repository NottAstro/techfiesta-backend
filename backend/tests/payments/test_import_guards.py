"""C-1 (adoption section 2): the import wall between the payments core and the business apps, checked in both
directions by AST, with a self-test of the guard."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APPS = Path(__file__).resolve().parents[2] / "apps"
CORE_FORBIDDEN = ("apps.registrations", "apps.ledger", "apps.events", "apps.content")
SEAM = {"apps.payments.api", "apps.payments.payables"}


def payments_imports(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.level == 0
            and node.module.startswith("apps.payments")
        ):
            if node.module == "apps.payments":
                found |= {f"apps.payments.{alias.name}" for alias in node.names}
            else:
                found.add(node.module)
        elif isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names if alias.name.startswith("apps.payments")}
    return found


def forbidden_imports(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
    return {name for name in found if name.startswith(CORE_FORBIDDEN)}


@pytest.mark.srs("FR-PAY-1", "infrastructure", scope="infrastructure")
def test_the_payments_core_imports_no_business_app_and_a_business_app_only_the_seam():
    core_problems, wall_problems = [], []
    for path in sorted(APPS.rglob("*.py")):
        rel = path.relative_to(APPS).as_posix()
        source = path.read_text(encoding="utf-8")
        if rel.startswith("payments/") and "/migrations/" not in rel:
            core_problems += [f"{rel}: {name}" for name in forbidden_imports(source)]
        elif not rel.startswith(
            (
                "payments/",
                "idempotency/",
                "festival/",
                "core/",
                "accounts/",
                "audit/",
                "access/",
                "reconciliation/",
            )
        ):
            # `reconciliation/` (4.14b1, deliberate): the Admin reader of the payments core. It calls
            # `payments.reconcile` unchanged and reads the payment tables; it is no payable and no consumer of
            # the seam. Nothing in `payments/` imports it (the core check above still covers `payments/`).
            # a business app (registrations, later): only the two seam modules, and only from its own code
            if "/migrations/" in rel or rel.startswith("ledger/"):
                continue
            # 4.14a1: the read-only analytics reports may import the payment MODELS (to count), nothing else.
            # 4.15b: the purge service reads payments only through the payments app's purge hooks.
            allowed = SEAM | ({"apps.payments.models"} if rel.startswith("analytics/") else set())
            if rel == "privacy/service.py":
                allowed = allowed | {"apps.payments.purge_hooks"}
            wall_problems += [f"{rel}: {name}" for name in payments_imports(source) if name not in allowed]
    assert core_problems == [] and wall_problems == []


@pytest.mark.srs("FR-PAY-1", "infrastructure", scope="infrastructure")
def test_the_guard_recognises_every_import_form():
    assert forbidden_imports("from apps.ledger.engine import lock") == {"apps.ledger.engine"}
    assert forbidden_imports("import apps.registrations.models") == {"apps.registrations.models"}
    assert forbidden_imports("from apps.accounts import models") == set()
    assert payments_imports("from apps.payments import payables") == {"apps.payments.payables"}
    assert payments_imports("from apps.payments.processing import process") == {"apps.payments.processing"}
    assert payments_imports("import apps.payments.models") == {"apps.payments.models"}
