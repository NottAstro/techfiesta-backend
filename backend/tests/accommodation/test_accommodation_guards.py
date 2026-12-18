"""Structural guards of the accommodation app (4.13a plan sections 12, 13): no refund path (FR-ACM-18,
FR-ACM-19a,
AT-ACM-09, AT-ACM-10a), the import seam both ways, who may write what, and no personal value in a log line or
a
keyword-unpacked call (TD-49 (a)).

AT-ACM-10a is an AST check for defined or called `*refund*` names (adoption L-1): the one word that appears in
the code is the non-refundable notice constant the SRS requires, which is a constant, never a function."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from django.urls import get_resolver

from apps.accommodation import booking_urls, wording
from apps.notifications import templates

pytestmark = pytest.mark.django_db
APPS = Path(__file__).resolve().parents[2] / "apps"
ACCOMMODATION = APPS / "accommodation"
PAYMENTS = APPS / "payments"


def modules(root: Path):
    for path in sorted(root.rglob("*.py")):
        if "migrations" not in path.parts and "__pycache__" not in path.parts:
            yield path, ast.parse(path.read_text(encoding="utf-8"))


def _names(tree: ast.AST, *, attributes: bool = True):
    """Defined and called names (and, for the accommodation app, every attribute name). The payments adapter
    names the gateway's inbound `payment.refunded` event kind; that is a classification of what the gateway
    reports, never a call that moves money, so payments is scanned for definitions and calls only."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield node.name
        elif isinstance(node, ast.Call):
            func = node.func
            yield func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        elif attributes and isinstance(node, ast.Attribute):
            yield node.attr


@pytest.mark.srs("FR-ACM-19a", "AT-ACM-10a")
def test_at_acm_10a_no_module_defines_or_calls_a_refund():
    for root in (ACCOMMODATION, PAYMENTS):
        for path, tree in modules(root):
            # `Reservation.refund()` of the rate limiter gives a counted attempt back; it never moves money.
            allowed = {"refund"} if path.name == "submission.py" else set()
            # 4.13e (owner decision ED-C51): the cash record writes down cash the warden paid back by hand.
            # Its refund names are two constants; `test_the_cash_record_moves_no_money` below proves
            # the two cash modules cannot reach the payments module, so no money moves from here.
            if path.name in (
                "cash.py",
                "cash_views.py",
                "verify.py",
            ):  # the kind constant REFUND, the audit action constant
                allowed = {"ACCOMMODATION_CASH_REFUNDED", "REFUND"}
            found = _names(tree, attributes=root is ACCOMMODATION)
            bad = {n for n in found if re.search(r"refund|chargeback|reimburs", n, re.I)} - allowed
            assert not bad, f"{path.name} defines or calls {bad}"


@pytest.mark.srs("FR-ACM-19a", "AT-ACM-10a")
def test_the_cash_record_moves_no_money():
    """4.13e: the cash record only writes down what happened outside the system. Neither cash module imports
    the
    payments module, the ledger or a payment adapter, so it cannot start, capture or return a payment."""
    for name in ("cash.py", "cash_views.py"):
        tree = ast.parse((ACCOMMODATION / name).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
        assert not [m for m in imported if m.startswith(("apps.payments", "apps.ledger"))], (name, imported)
        assert not [m for m in imported if m.endswith(("payable", "selectors"))] or name == "cash_views.py", (
            name
        )
    assert not [n for n in dir(booking_urls) if "payment" in n.lower() and "cash" in n.lower()]


@pytest.mark.srs("FR-ACM-19a", "AT-ACM-10a")
def test_at_acm_10a_the_adapter_has_no_refund_method_and_no_template_key_or_task_names_one():
    from apps.payments.adapters import base

    assert not [n for n in dir(base) if re.search(r"refund", n, re.I)]
    assert not [k for k in templates.REGISTRY if "refund" in k]
    from django.conf import settings

    assert not [n for n, e in settings.CELERY_BEAT_SCHEDULE.items() if "refund" in n + e["task"]]


@pytest.mark.srs("FR-ACM-18", "AT-ACM-09")
def test_at_acm_09_no_accommodation_or_payments_route_cancels_withdraws_or_refunds():
    def walk(patterns, prefix=""):
        for entry in patterns:
            text = prefix + str(entry.pattern)
            if hasattr(entry, "url_patterns"):
                yield from walk(entry.url_patterns, text)
            else:
                yield text, entry.name or ""

    scoped = [
        (path, name)
        for path, name in walk(get_resolver().url_patterns)
        if "accommodation" in path or "payments" in path
    ]
    assert scoped
    for path, name in scoped:
        # 4.13e: "cancel" on a cash record cancels a written-down record, never a booking or a payment.
        if path.startswith("api/admin/accommodation/cash/") and name == "admin-accommodation-cash-cancel":
            continue
        assert not re.search(r"refund|cancel|withdraw|delete", path + name, re.I), (path, name)
    names = {entry.name for entry in booking_urls.urlpatterns}
    assert len(names) == len(booking_urls.urlpatterns)


@pytest.mark.srs("FR-ACM-18", "AT-ACM-09")
def test_at_acm_09_a_refund_shaped_request_to_every_participant_route_is_refused_and_writes_nothing():
    from apps.accommodation.models import Application
    from tests.access.helpers import signed_in
    from tests.accommodation.world import external, make_application, open_booking, post

    open_booking()
    person = external()
    row = make_application(person)
    api = signed_in(person)
    base = "/api/accommodation"
    for url in (f"{base}/applications", f"{base}/applications/{row.ref}", f"{base}/preference", f"{base}/me"):
        for method in ("delete", "put", "patch"):
            response = getattr(api.client, method)(
                url, '{"refund": true}', content_type="application/json", HTTP_X_CSRFTOKEN=api.token
            )
            assert response.status_code in (400, 404, 405, 409), (url, method, response.status_code)
    assert post(api, f"{base}/applications/{row.ref}/refund", {}).status_code == 404
    assert Application.objects.get(pk=row.pk).state == "SUBMITTED"


def test_the_wording_check_catches_the_money_back_family_and_allows_the_negations_the_srs_needs():
    for text in (
        "We will refund you",
        "REFUND",
        "re​fund",
        "your money back",
        "fee will be returned",
        "reimbursed",
        "charge reversed",
        "compensation follows",
        "we repay you",
        "chargeback",
        "the amount is returned",
    ):
        assert wording.money_back_wording(text), text
    for text in (
        "Accommodation payments are non-refundable.",
        "No refunds are given.",
        "not refundable",
        "Hello",
    ):
        assert wording.money_back_wording(text) is None, text


def test_the_app_imports_only_the_two_payments_seam_modules_and_payments_imports_nothing_of_it():
    allowed = {"apps.payments.api", "apps.payments.payables"}
    for path, tree in modules(ACCOMMODATION):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("apps.payments"):
                if node.module == "apps.payments":
                    assert {a.name for a in node.names} <= {"api", "payables"}, path.name
                else:
                    assert node.module in allowed, (path.name, node.module)
    for path, tree in modules(PAYMENTS):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("apps.accommodation"), path.name


def _update_keywords(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in (
            "update",
            "create",
            "update_or_create",
        ):
            yield node, {k.arg for k in node.keywords if k.arg}


def test_only_the_named_modules_write_the_state_the_occupants_and_the_recorded_genders():
    state_writers = {
        "payable.py",
        "expiry.py",
        "review.py",
        "submission.py",
        "completion.py",
    }  # submission inserts SUBMITTED; completion moves CONFIRMED -> COMPLETED
    release_writers = {"expiry.py"}
    occupant_writers = {"submission.py"}
    for path, tree in modules(ACCOMMODATION):
        text = path.read_text(encoding="utf-8")
        for node, keys in _update_keywords(tree):
            if "state" in keys and getattr(node.func, "attr", "") == "update":
                assert path.name in state_writers, (path.name, "writes a state")
            if "released_at" in keys:
                assert path.name in release_writers, (path.name, "releases an occupant")
        if "Occupant.objects.create" in text:
            assert path.name in occupant_writers, path.name
        if "PAID" in text and "state=ApplicationState.PAID" in text:
            assert path.name == "payable.py", "PAID is written only by the verified-payment handler"
        assert "ParticipantGender.objects.create" not in text or path.name == "genders.py"


def test_no_view_unpacks_keywords_and_no_log_line_names_a_personal_value():
    for path, tree in modules(ACCOMMODATION):
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if path.name.startswith("booking_"):
                    assert not any(k.arg is None for k in node.keywords), (path.name, "** in a call")
                func = node.func
                if (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id in ("logger", "logging")
                ):
                    text = ast.dump(node).lower()
                    for word in ("gender", "welfare", "medical", "phone", "email", "mobile"):
                        assert word not in text, (path.name, word)


def test_no_text_column_of_the_booking_tables_is_a_free_name_for_a_person():
    from apps.accommodation import models

    forbidden = {"name", "email", "mobile", "gender_label", "college", "room", "bed"}
    for model in (models.Application, models.Occupant, models.Settings, models.ApplicationPayment):
        assert not {f.name for f in model._meta.get_fields()} & forbidden
