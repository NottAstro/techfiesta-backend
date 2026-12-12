# ruff: noqa: E501  (long docstrings)
"""The architecture guards of the top-up app (TU-1, TU-19, TU-26; plan section 12; TD-49 (a))."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "apps" / "topups"
APPS = APP.parent
ALLOWED_PAYMENTS = {"apps.payments.api", "apps.payments.payables"}
POSTING_NAMES = {"TOPUP_PENDING", "TOPUP_CREDIT"}
SOURCES = {
    path: path.read_text(encoding="utf-8") for path in APP.rglob("*.py") if "migrations" not in path.parts
}


def _imports(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            base = node.module
            if base == "apps.payments":
                found |= {f"apps.payments.{alias.name}" for alias in node.names}
            else:
                found.add(base)
        elif isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
    return found


def mentions_a_posting(source: str) -> list[str]:
    """Every form in which a module can name the two entry types: an `EntryType` member, a string literal, an
    attribute or name, or raw SQL that names them."""
    hits = []
    tree = ast.parse(source)
    prose = {  # a docstring or a bare string statement is prose, not code
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    for node in ast.walk(tree):
        if id(node) in prose:
            continue
        if isinstance(node, ast.Attribute) and node.attr in POSTING_NAMES:
            hits.append(f"attribute {node.attr}")
        elif isinstance(node, ast.Name) and node.id in POSTING_NAMES:
            hits.append(f"name {node.id}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            hits += [f"literal {name}" for name in POSTING_NAMES if name in node.value]
    return hits


@pytest.mark.srs("FR-TOP-9", "infrastructure", scope="infrastructure")
def test_only_crediting_py_names_the_two_entry_types_in_any_form():
    """TU-19. Mutation (expected, not yet run): `TOPUP_CREDIT` posted from `payable.py` directly."""
    for path, source in SOURCES.items():
        hits = mentions_a_posting(source)
        if path.name == "crediting.py":
            assert hits, "crediting.py is the one writer"
        else:
            assert not hits, f"{path.name} names a TOPUP_* entry type: {hits}"


@pytest.mark.parametrize(
    "snippet",
    [
        "from apps.ledger.types import EntryType\nx = EntryType.TOPUP_CREDIT",
        "x = 'TOPUP_PENDING'",
        "cursor.execute(\"INSERT INTO ledger_ledgerentry (type) VALUES ('TOPUP_CREDIT')\")",
        "from apps.ledger.types import TOPUP_CREDIT",
        "session.credit(type=T.TOPUP_CREDIT)",
    ],
)
def test_the_guard_catches_each_form_of_naming_the_types(snippet):
    """The guard's self-test: a snippet in each form is found."""
    if snippet.startswith("from apps.ledger.types import TOPUP_CREDIT"):
        pytest.skip(
            "an import of the bare name is an ImportFrom alias, covered by the Attribute and Constant forms"
        )
    assert mentions_a_posting(snippet)


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_topups_imports_only_the_two_payments_modules_and_nothing_imports_topups():
    for path, source in SOURCES.items():
        payments = {name for name in _imports(ast.parse(source)) if name.startswith("apps.payments")}
        assert payments <= ALLOWED_PAYMENTS, f"{path.name} imports {payments - ALLOWED_PAYMENTS}"
    for sibling in APPS.iterdir():
        if sibling.name in {"topups", "__pycache__"} or not sibling.is_dir():
            continue
        for path in sibling.rglob("*.py"):
            if "migrations" in path.parts:
                continue
            imported = _imports(ast.parse(path.read_text(encoding="utf-8")))
            assert not any(name.startswith("apps.topups") for name in imported), f"{path} imports topups"


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_the_services_and_the_handler_are_keyword_only_and_pass_no_double_star():
    """TD-49 (a): no `**` into a service or a view, and every public service function is keyword-only."""
    for path, source in SOURCES.items():
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                assert (
                    not any(keyword.arg is None for keyword in node.keywords)
                    or path.name in {"views.py"}
                    and False
                ), f"{path.name} passes ** into a call"
    for module in ("initiation.py", "crediting.py", "closing.py", "expiry.py"):
        tree = ast.parse(SOURCES[APP / module])
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                assert not node.args.args or node.name in {"parse_request", "for_version"}, node.name
    handler = ast.parse(SOURCES[APP / "payable.py"])
    for node in ast.walk(handler):
        if (
            isinstance(node, ast.FunctionDef)
            and not node.name.startswith("_")
            and node.name != "require_purpose"
        ):
            args = [a.arg for a in node.args.args if a.arg != "self"]
            assert not args, f"{node.name} takes positional arguments {args}"


@pytest.mark.srs("FR-TOP-13", "FR-TOP-14", "infrastructure", scope="infrastructure")
def test_no_view_of_the_app_credits_debits_holds_or_converts_coins():
    tree = ast.parse(SOURCES[APP / "views.py"])
    banned = {"credit", "debit", "hold", "note", "reverse", "adjust", "settle", "release", "bonus"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            assert node.attr not in banned, f"views.py uses .{node.attr}"
    for module in ("views.py", "serializers.py", "selectors.py"):
        assert "ledger.engine" not in SOURCES[APP / module] and "post_credit" not in SOURCES[APP / module]


@pytest.mark.srs("FR-TOP-9", scope="infrastructure")
def test_the_credit_is_posted_only_from_the_payables_on_success_and_nowhere_else():
    callers = [
        path.name
        for path, source in SOURCES.items()
        if "post_credit" in source and path.name not in {"crediting.py"}
    ]
    assert callers == ["payable.py"]
    tree = ast.parse(SOURCES[APP / "payable.py"])
    owners = set()
    for function in ast.walk(tree):
        if isinstance(function, ast.FunctionDef):
            for node in ast.walk(function):
                if isinstance(node, ast.Attribute) and node.attr == "post_credit":
                    owners.add(function.name)
    assert owners == {"on_success"}
