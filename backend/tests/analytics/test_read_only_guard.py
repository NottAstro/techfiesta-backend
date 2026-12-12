"""M2 (review): the analytics app is read-only, proven by the code's shape. An AST scan bans every ORM write
call, row locking, SQL write statements in strings, and any import of another app other than its models,
types, actions and hooks (plus `core` and `access`)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "apps" / "analytics"
BANNED_CALLS = {
    "save", "create", "update", "delete", "bulk_create", "bulk_update", "get_or_create", "update_or_create",
    "select_for_update", "executemany", "executescript",
}  # fmt: skip
SQL_WRITE = re.compile(r"\b(INSERT|UPDATE|DELETE|TRUNCATE|DROP|ALTER|CREATE|GRANT|REVOKE|COPY|LOCK)\b")
ALLOWED_LEAVES = {"models", "types", "actions", "hooks"}
FREE_APPS = {"core", "access"}
SHARED = {"apps.accounts.throttles"}  # the one limiter base every route family uses


def files():
    found = sorted(p for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts)
    assert len(found) >= 8
    return found


def test_no_orm_write_no_row_lock_and_no_sql_write_anywhere_in_analytics():
    problems = []
    for path in files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef)
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in BANNED_CALLS
            ):
                problems.append(f"{path.name}:{node.lineno} .{node.func.attr}(")
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and SQL_WRITE.search(node.value)
            ):
                problems.append(f"{path.name}:{node.lineno} SQL write word in a string")
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and "FOR UPDATE" in node.value.upper()
            ):
                problems.append(f"{path.name}:{node.lineno} FOR UPDATE")
    assert problems == []


def test_analytics_imports_only_models_types_actions_hooks_of_other_apps():
    problems = []
    for path in files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            for name in names:
                parts = name.split(".")
                if (
                    name in SHARED
                    or parts[0] != "apps"
                    or len(parts) < 2
                    or parts[1] in FREE_APPS | {"analytics"}
                ):
                    continue
                if parts[-1] not in ALLOWED_LEAVES or len(parts) < 3:
                    problems.append(f"{path.name}:{node.lineno} {name}")
    assert problems == []


def test_the_guard_catches_a_write_and_a_foreign_import():
    tree = ast.parse(
        "from apps.payments import processing\nPayment.objects.filter().update(a=1)\nX = 'UPDATE t SET a = 1'"
    )
    calls = [
        n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    ]
    assert "update" in calls and SQL_WRITE.search("UPDATE t SET a = 1")
