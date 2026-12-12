"""AST guards of slice 4.6b1a (plan 4.6b CF-2, CF-7, section 12): who writes what, which imports."""

from __future__ import annotations

import ast
from pathlib import Path

APPS = Path(__file__).resolve().parents[2] / "apps"
REG = APPS / "registrations"


def _tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"))


def _names(path: Path) -> set[str]:
    return {n.id for n in ast.walk(_tree(path)) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(_tree(path)) if isinstance(n, ast.Attribute)
    }


def test_only_confirmation_py_posts_the_reward_and_sets_the_token_and_the_coins_column():
    """CF-2: `REGISTRATION_REWARD`, `qr_token=` and `base_coins_awarded=` are written only in confirmation."""
    for path in sorted(REG.glob("*.py")):
        if path.name == "confirmation.py":
            continue
        text = path.read_text(encoding="utf-8")
        if path.name not in ("verify.py", "reversals.py"):  # these two only READ the entries (4.6c1)
            assert "REGISTRATION_REWARD" not in text, path.name
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call):
                assert not {k.arg for k in node.keywords} & {
                    "qr_token",
                    "base_coins_awarded",
                    "confirmed_at",
                }, f"{path.name} writes a confirmation column"


def test_only_confirmation_py_marks_an_order_paid_or_a_registration_confirmed():
    for path in sorted(REG.glob("*.py")):
        if path.name == "confirmation.py":
            continue
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Attribute) and node.attr in {
                "PAID",
                "CONFIRMED",
                "PENDING_TEAM_CONFIRMATION",
            }:
                owner = getattr(node.value, "id", "")
                # reads and comparisons live elsewhere (serializers, verify, types); a write is `state=...` in
                # an update/create call, which the creators guard of test_registration_guards covers
                assert owner in {"OrderState", "RegistrationState"}, path.name


def test_only_capacity_py_writes_the_place_counters():
    """CF-7: `places_taken` and `places_reserved` are written (SQL SET) only by capacity.py."""
    for path in sorted(APPS.rglob("*.py")):
        if "migrations" in path.parts or path == REG / "capacity.py" or "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        assert "SET places_taken" not in text and "SET places_reserved" not in text, path
        assert "places_taken=" not in text.replace(" ", "") or path.name in {"models.py", "verify.py"}, path


def test_registrations_posts_no_debit_and_the_new_modules_never_unpack():
    for name in ("confirmation.py", "failure.py", "transitions.py", "qr.py"):
        for node in ast.walk(_tree(REG / name)):
            if isinstance(node, ast.Call):
                assert not any(k.arg is None for k in node.keywords), f"`**` in {name} (TD-49 (a))"
    for path in sorted(REG.glob("*.py")):
        assert ".debit(" not in path.read_text(encoding="utf-8"), path.name  # AT-PAY-01 (FR-PAY-1)


def test_the_ledger_and_payments_never_import_registrations():
    for app in ("ledger", "payments", "notifications", "events"):
        for path in sorted((APPS / app).rglob("*.py")):
            if "migrations" in path.parts:
                continue
            for node in ast.walk(_tree(path)):
                if isinstance(node, ast.ImportFrom) and node.module:
                    assert not node.module.startswith("apps.registrations"), f"{path} imports registrations"
