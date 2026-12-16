# ruff: noqa: E501  (long lines in test data)
"""AT-REG-17, FR-REG-34, FR-TEAM-49 cancellation half (slice 4.6d1; ED-C3; plan 4.6d section 13): a cancelled or
voided registration is never refunded, and no refund path exists in the product.

Refunds are the owner's decision (ED-C3) and nothing here builds one. The guard is an AST and route inventory
over the money-adjacent code: no route, no function or class, no entry type, no payment state and no gateway
adapter method has "refund" in its name. The two allowed exceptions are not refunds: the rate limiter's
`refund()` hands one counted attempt back to its caller (`accounts/throttles.py`), and the payments core
RECOGNISES a gateway's inbound `REFUNDED` notice to list it in reconciliation (`EventKind.REFUNDED` and
`ReceiptOutcome.REFUNDED`: "no state change", PY-6), which it never initiates.
The other half of AT-REG-17 (after every cancellation and VOID path the payment row is unchanged: SUCCESS,
no new row) is proved where those paths are built: 4.6d1 CP-2 and CP-3, and 4.6d2."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from django.conf import settings

from apps.ledger.types import EntryType
from apps.payments import types as payment_types
from apps.payments.adapters.base import GatewayAdapter
from tests.security.routes import walk

pytestmark = pytest.mark.django_db

APPS = Path(settings.BASE_DIR) / "apps"
# (module, name) pairs that are named "refund" and are not a money refund; each with its reason above.
ALLOWED_DEFINITIONS = frozenset({("accounts/throttles.py", "refund")})
ALLOWED_PAYMENT_MEMBERS = frozenset({("EventKind", "REFUNDED"), ("ReceiptOutcome", "REFUNDED")})


def _definitions(tree: ast.AST):
    """Every function, method and class defined. Constants are not scanned here: the no-refund STATEMENTS of
    the accommodation and top-up screens ("non-refundable") are text, and the vocabularies that could carry a
    refund (entry types, payment states, gateway events) are checked member by member below."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield node.name, node.lineno


def refund_definitions(source: str, module: str) -> list[str]:
    found = []
    for name, line in _definitions(ast.parse(source)):
        if "refund" in name.lower() and (module, name) not in ALLOWED_DEFINITIONS:
            found.append(f"{module}:{line} {name}")
    return found


@pytest.mark.srs("AT-REG-17", "FR-REG-34")
@pytest.mark.srs("AT-REG-17", "FR-REG-34", "FR-TEAM-49", scope="infrastructure")
def test_no_route_has_refund_in_its_path_or_name():
    offenders = [(r.url, r.name) for r in walk("config.urls") if "refund" in f"{r.url} {r.name}".lower()]
    assert offenders == []


@pytest.mark.srs("AT-REG-17", "FR-REG-34", "FR-TEAM-49", scope="infrastructure")
def test_no_function_method_or_class_in_the_product_is_named_refund():
    offenders = []
    for path in APPS.rglob("*.py"):
        module = path.relative_to(APPS).as_posix()
        if "/migrations/" in module:
            continue
        offenders += refund_definitions(path.read_text(encoding="utf-8"), module)
    assert offenders == []


@pytest.mark.srs("AT-REG-17", "FR-REG-34")
@pytest.mark.srs("AT-REG-17", "FR-REG-34", scope="infrastructure")
def test_there_is_no_refund_entry_type_payment_state_or_adapter_method():
    assert [t for t in EntryType if "refund" in f"{t.name} {t.value}".lower()] == []
    for name in ("State", "Source", "Reason", "Flow", "TargetType", "AppliedOutcome", "DeadlineSource"):
        enum = getattr(payment_types, name)
        assert [m for m in enum if "refund" in f"{m.name} {m.value}".lower()] == [], name
    recognised = {
        (cls.__name__, m.name)
        for cls in (payment_types.EventKind, payment_types.ReceiptOutcome)
        for m in cls
        if "refund" in m.name.lower()
    }
    assert recognised == ALLOWED_PAYMENT_MEMBERS  # an inbound notice the core only lists (PY-6)
    assert [n for n in vars(GatewayAdapter) if "refund" in n.lower()] == []


def test_the_scan_sees_a_planted_refund_function_method_and_class():
    source = "def issue_refund(): ...\nclass RefundService:\n    def refund_all(self): ...\ndef fine(): ...\n"
    assert refund_definitions(source, "x.py") == [
        "x.py:1 issue_refund",
        "x.py:2 RefundService",
        "x.py:3 refund_all",
    ]
    assert refund_definitions("def refund(self): ...", "accounts/throttles.py") == []
    assert refund_definitions("def refund(self): ...", "payments/api.py") == ["payments/api.py:1 refund"]
