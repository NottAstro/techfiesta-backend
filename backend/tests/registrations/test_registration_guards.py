# ruff: noqa: E501  (long lines in test data and SQL text)
"""AST guards (plan section 14; CK-7 (b), TD-49 (a)): only `capacity.py` writes `places_reserved`; only
`checkout.py` and `expiry.py` create or advance the registration models; no `**` unpacking in the views; every
service is keyword-only."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from apps.registrations import checkout, expiry

APPS = Path(__file__).resolve().parents[2] / "apps"
MODELS = ("RegistrationOrder", "CapacityReservation", "Registration", "OrderLineItem", "OrderStateChange")


def _sources(root: Path):
    for path in sorted(root.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        yield path, path.read_text(encoding="utf-8")


@pytest.mark.srs("FR-REG-10b", scope="infrastructure")
def test_only_capacity_py_writes_places_reserved():
    writers = set()
    for path, text in _sources(APPS):
        if re.search(r"places_reserved\s*(=|\+=|-=)(?!=)|places_reserved\s*=\s*\(|SET places_reserved", text):
            writers.add(path.relative_to(APPS).as_posix())
    # models.py declares the column; the other hits are reads or the capacity module itself
    assert writers - {"events/models.py"} == {"registrations/capacity.py"}


def test_only_checkout_and_expiry_create_or_advance_the_registration_models():
    creators = set()
    for path, text in _sources(APPS / "registrations"):
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = node.func.value
                attr = node.func.attr
                if attr in {"create", "bulk_create", "update"} and isinstance(owner, ast.Attribute):
                    root = owner.value
                    if (
                        isinstance(root, ast.Name)
                        and root.id in MODELS
                        or (
                            isinstance(owner.value, ast.Call)
                            and isinstance(owner.value.func, ast.Attribute)
                            and isinstance(owner.value.func.value, ast.Attribute)
                            and getattr(owner.value.func.value.value, "id", "") in MODELS
                        )
                    ):
                        creators.add(path.name)
    # Deliberate change (4.6b1a, CF-2; 4.6c1): confirmation.py and failure.py advance the models too, and an
    # acceptance (invitations.py) creates a member's registration.
    assert creators == {"checkout.py", "expiry.py", "confirmation.py", "failure.py", "invitations.py"}


def test_the_views_never_unpack_into_a_service():
    tree = ast.parse((APPS / "registrations" / "views.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            assert not any(k.arg is None for k in node.keywords), "`**` in a view call (TD-49 (a))"


@pytest.mark.parametrize(
    "service", [checkout.submit, checkout.validate, expiry.expire_order, expiry.expire_inline]
)
def test_the_services_are_keyword_only(service):
    kinds = {p.kind for p in inspect.signature(service).parameters.values()}
    assert kinds == {inspect.Parameter.KEYWORD_ONLY}


import re  # noqa: E402
