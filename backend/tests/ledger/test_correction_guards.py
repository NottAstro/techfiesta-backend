"""FR-RBAC-5, FR-LDG-17 (held), TD-49 (a) (4.4b plan AJ-16, review M-3): only `ledger/corrections.py` posts a
correction, and no staff view passes `**` into a service.

The guard reads every module in `apps/` (migrations and the engine itself excepted) and refuses:
* any attribute call `.adjust(`;
* any attribute call `.reverse(entry_id=...)` (a QuerySet's `.reverse()` takes no argument);
* any call with a `type=` argument that resolves, as a constant, a string literal or either with `.value`,
  to `MANUAL_CREDIT`, `MANUAL_DEBIT`, `ADJUSTMENT` or `REVERSAL`; constants are collected at every scope;
* a `**` splat into a `credit`, `debit`, `reverse` or `adjust` call (its `type` could come from anywhere);
* `getattr(<anything>, "adjust")` or `getattr(<anything>, "reverse")`.
Tests are exempt: they post these types directly to exercise the engine. The converse is `ledger_verify`'s:
every such entry belongs to exactly one APPLIED request (`test_correction_verify.py`). Slices 4.8 (flag-raised
reversals) and 4.11a (top-up reversals) must go through the workflow, or this guard fails."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from django.conf import settings

APPS = Path(settings.BASE_DIR) / "apps"
CORRECTION_TYPES = frozenset({"MANUAL_CREDIT", "MANUAL_DEBIT", "ADJUSTMENT", "REVERSAL", "TOPUP_REVERSAL"})
POSTING_METHODS = frozenset({"credit", "debit", "reverse", "adjust"})
ALLOWED = frozenset({"ledger/corrections.py", "ledger/engine.py"})
READS = frozenset({"filter", "exclude", "get", "Q"})  # `type=` in a query posts nothing


def _resolve(node: ast.AST, constants: dict[str, str]) -> str | None:
    """A string a node stands for: a literal, `EntryType.NAME`, `EntryType("NAME")`, or a module-level name
    bound to one of those."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Attribute):
        if node.attr == "value":  # `EntryType.MANUAL_DEBIT.value` stands for `EntryType.MANUAL_DEBIT`
            return _resolve(node.value, constants)
        return node.attr
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords:
        return _resolve(node.args[0], constants)  # EntryType("MANUAL_DEBIT")
    return None


def correction_sites(source: str) -> list[str]:
    """Every place in `source` that posts, or could post, a correction type."""
    tree = ast.parse(source)
    constants: dict[str, str] = {}
    for node in ast.walk(tree):  # `NAME = EntryType.X` or `NAME = "X"` at any scope (a flat, cautious map)
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            value = _resolve(node.value, {})
            if value in CORRECTION_TYPES:
                constants[node.targets[0].id] = value
    sites: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute):
            if node.func.attr == "adjust":
                sites.append(f"line {node.lineno}: .adjust(")
            if node.func.attr == "reverse" and any(keyword.arg == "entry_id" for keyword in node.keywords):
                sites.append(f"line {node.lineno}: .reverse(entry_id=")
        if isinstance(node.func, ast.Attribute) and node.func.attr in POSTING_METHODS:
            if any(keyword.arg is None for keyword in node.keywords):
                sites.append(f"line {node.lineno}: ** into .{node.func.attr}(")
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in ("adjust", "reverse")
        ):
            sites.append(f"line {node.lineno}: getattr(..., {node.args[1].value!r})")
        name = getattr(node.func, "attr", getattr(node.func, "id", None))
        for keyword in () if name in READS else node.keywords:
            if keyword.arg == "type" and _resolve(keyword.value, constants) in CORRECTION_TYPES:
                sites.append(f"line {node.lineno}: type={_resolve(keyword.value, constants)}")
    return sites


def _apps_files():
    for path in sorted(APPS.rglob("*.py")):
        if "migrations" not in path.parts:
            yield path.relative_to(APPS).as_posix(), path.read_text(encoding="utf-8")


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-17", scope="infrastructure")
def test_only_the_correction_workflow_posts_a_correction_type():
    """Mutation (expected, not yet run): an `entry = session.reverse(entry_id=...)` in any other module of
    `apps/` (a flag reversal, a top-up reversal) fails here until it goes through `ReversalRequest`."""
    offenders = {}
    for rel, text in _apps_files():
        if rel in ALLOWED:
            continue
        found = correction_sites(text)
        if found:
            offenders[rel] = found
    assert offenders == {}


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-17", scope="infrastructure")
def test_the_guard_is_not_vacuous_the_workflow_itself_posts_all_four_kinds():
    text = dict(_apps_files())["ledger/corrections.py"]
    sites = " ".join(correction_sites(text))
    for needle in (".adjust(", ".reverse(entry_id=", "type=MANUAL_CREDIT", "type=MANUAL_DEBIT"):
        assert needle in sites, needle


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-17", scope="infrastructure")
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("session.adjust(participant=1, direction=d, amount=5)", ".adjust("),
        ("self.engine_session.reverse(entry_id=7, correlation_id=c, reason='x')", ".reverse(entry_id="),
        ("session.credit(type=EntryType.MANUAL_CREDIT, amount=5)", "type=MANUAL_CREDIT"),
        ("session.debit(type=EntryType.MANUAL_DEBIT, amount=5)", "type=MANUAL_DEBIT"),
        ("session.debit(type='MANUAL_DEBIT', amount=5)", "type=MANUAL_DEBIT"),  # a string literal
        ('session.credit(type="MANUAL_CREDIT", amount=5)', "type=MANUAL_CREDIT"),
        ("session.reverse(entry_id=1, type=EntryType.REVERSAL)", "type=REVERSAL"),
        ("session.credit(type=EntryType('ADJUSTMENT'))", "type=ADJUSTMENT"),
        (
            "KIND = EntryType.MANUAL_DEBIT\nsession.debit(type=KIND, amount=5)",
            "type=MANUAL_DEBIT",
        ),  # a constant
        ("KIND = 'REVERSAL'\nsession.credit(type=KIND, amount=5)", "type=REVERSAL"),
        ("session.credit(type=EntryType.MANUAL_DEBIT.value, amount=5)", "type=MANUAL_DEBIT"),  # `.value`
        ("KIND = EntryType.REVERSAL.value\nsession.credit(type=KIND)", "type=REVERSAL"),
        ("def post():\n    kind = EntryType.ADJUSTMENT\n    session.credit(type=kind)", "type=ADJUSTMENT"),
        ("session.credit(**arguments)", "** into .credit("),
        ("session.debit(participant=1, **arguments)", "** into .debit("),
        ("session.reverse(**arguments)", "** into .reverse("),
        ("session.adjust(**arguments)", "** into .adjust("),
        ("getattr(session, 'adjust')(participant=1)", "getattr(..., 'adjust')"),
        ('post = getattr(engine_session, "reverse")', "getattr(..., 'reverse')"),
    ],
)
def test_self_test_each_form_of_a_correction_posting_is_found(source, expected):
    """One per form: the attribute calls, the enum member, the string literal, a call wrapping either, and a
    module-level constant."""
    assert any(expected in site for site in correction_sites(source)), correction_sites(source)


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-17", scope="infrastructure")
@pytest.mark.parametrize(
    "source",
    [
        "LedgerEntry.objects.filter(type=EntryType.REVERSAL.value)",  # a read
        "Q(type=EntryType.REVERSAL.value)",
        "queryset.reverse()",  # a QuerySet's reverse takes no entry_id
        "session.credit(type=EntryType.QUEST_REWARD, amount=5)",
        "session.debit(type='CHALLENGE_ACCEPT_FEE', amount=5)",
        "KIND = EntryType.QUEST_REWARD\nsession.credit(type=KIND, amount=5)",
        "audit.record(action, reverse=True)",
        "def adjust(self):\n    return 1",  # a definition is not a posting
        "getattr(session, 'credit')",
        "dict(**defaults)",
        "audit.record(action, **metadata)",
        "def post():\n    kind = EntryType.QUEST_REWARD\n    session.credit(type=kind)",
    ],
)
def test_self_test_ordinary_calls_are_not_flagged(source):
    assert correction_sites(source) == []


@pytest.mark.srs("FR-RBAC-5", "FR-API-6", "FR-LDG-17", scope="infrastructure")
def test_no_staff_view_passes_a_double_star_into_a_service():
    """TD-49 (a): every argument is named, so a stray body field can never reach a service call."""
    tree = ast.parse((APPS / "ledger" / "staff_views.py").read_text(encoding="utf-8"))
    splats = [
        f"line {node.lineno}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and any(keyword.arg is None for keyword in node.keywords)
    ]
    assert splats == []
