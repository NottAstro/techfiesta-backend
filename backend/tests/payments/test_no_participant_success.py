"""PY-14 / FR-API-24 / FR-PAY-5, FR-PAY-6 (AT-PAY-02): no participant-facing endpoint can mark a payment
successful. `processing.py` is the only SUCCESS writer, and only the webhook service, `reconcile.apply_missed`
and the reprocessing job call `process()`. The guard is an AST walk with a self-test for every form of
writer."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from apps.payments.models import Payment
from tests.payments import stub
from tests.payments.helpers import payer, refresh, signed_in, started
from tests.security.routes import ALL_METHODS, walk

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
APPS = Path(__file__).resolve().parents[2] / "apps"
# The modules that may name the SUCCESS state at all, and what each may do with it.
WRITER = {"payments/processing.py"}
VOCABULARY = {"payments/types.py"}
READERS = {
    # Deliberate addition (4.14a1): the analytics dashboard only reads payment states to count them.
    "analytics/reports/dashboard.py",
    # Deliberate addition (FR-ANL-3): the drill-down record lists filter payments by the same states.
    "analytics/reports/datasets.py",
    "payments/api.py",
    "payments/serializers.py",
    "payments/verify.py",
    "payments/reconcile.py",
    "payments/models.py",
    "payments/initiation.py",
    # Deliberate change (4.11a plan section 13.3): the top-up body reads a payment's state to show
    # `confirmed`, and `topups_verify` reads SUCCESS payments. Neither writes a payment.
    "topups/serializers.py",
    "topups/verify.py",
    # Deliberate change (4.11a2): the top-up exceptions view reads SUCCESS to name an unapplied payment.
    "topups/admin_serializers.py",
    "topups/reversal_evidence.py",  # and the reversal evidence reads it the same way
}
PROCESS_CALLERS = {
    "payments/webhook.py",
    "payments/reconcile.py",
    "payments/jobs.py",
    "payments/processing.py",
}
READ_CALLS = {"filter", "exclude", "get", "Q", "exists", "count", "values_list", "values"}


def mentions(source: str) -> list[tuple[str, int, str]]:
    """Every place the SUCCESS state is named: the enum member, a string literal, or a raw-SQL mention. Each
    is (form, line, context) where context is `read` (a comparison or a query filter) or `write`."""
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    found = []
    for node in ast.walk(tree):
        form = None
        if isinstance(node, ast.Attribute) and node.attr == "SUCCESS":
            form = "enum"
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.search(r"\bSUCCESS\b", node.value)
        ):
            form = "sql" if " " in node.value.strip() else "literal"
        if form is None or isinstance(parents.get(node), ast.Expr):  # a docstring is prose, not code
            continue
        cursor, context = node, "write"
        while cursor in parents:
            cursor = parents[cursor]
            if isinstance(cursor, ast.Compare):
                context = "read"
                break
            if isinstance(cursor, ast.Call):
                name = (
                    cursor.func.attr
                    if isinstance(cursor.func, ast.Attribute)
                    else getattr(cursor.func, "id", "")
                )
                if name in READ_CALLS:
                    context = "read"
                    break
            if isinstance(cursor, ast.keyword) and cursor.arg and cursor.arg.endswith(("__in", "state")):
                continue
        if form == "sql" and any(w in str(node.value).upper() for w in ("UPDATE", "SET ", "INSERT")):
            context = "write"
        elif form == "sql":
            context = "read"
        found.append((form, node.lineno, context))
    return found


def process_calls(source: str) -> int:
    return sum(
        1
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and getattr(node.func, "attr", getattr(node.func, "id", "")) == "process"
    )


@pytest.mark.srs("FR-API-24", "FR-PAY-5", "infrastructure", scope="infrastructure")
def test_only_processing_writes_the_success_state_and_only_three_modules_call_process():
    offenders, callers = [], set()
    for path in sorted(APPS.rglob("*.py")):
        rel = path.relative_to(APPS).as_posix()
        if "/migrations/" in rel or rel.startswith("payments/management"):
            continue
        source = path.read_text(encoding="utf-8")
        if not rel.startswith("payments/") and "apps.payments" not in source:
            continue  # another app's own enum has nothing to do with a payment
        for form, line, context in mentions(source):
            if rel in WRITER | VOCABULARY:
                continue
            if rel in READERS and context == "read":
                continue
            offenders.append(f"{rel}:{line} ({form}, {context})")
        if rel.startswith("payments/") and process_calls(source) and rel != "payments/processing.py":
            callers.add(rel)
        elif (
            not rel.startswith("payments/")
            and "processing" in source
            and "apps.payments" in source
            and process_calls(source)
        ):
            callers.add(rel)
    assert offenders == []
    assert callers <= PROCESS_CALLERS - {"payments/processing.py"}


@pytest.mark.srs("FR-API-24", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    ("snippet", "expected"),
    [
        ("payment.state = State.SUCCESS", [("enum", "write")]),
        ("Payment.objects.update(state='SUCCESS')", [("literal", "write")]),
        ("cursor.execute(\"UPDATE payments_payment SET state = 'SUCCESS'\")", [("sql", "write")]),
        ("if payment.state == State.SUCCESS: pass", [("enum", "read")]),
        ("Payment.objects.filter(state='SUCCESS')", [("literal", "read")]),
        ("x = 1", []),
    ],
)
def test_the_guard_recognises_every_form_of_success_writer(snippet, expected):
    found = [(form, context) for form, _, context in mentions(snippet)]
    assert found == expected


def test_the_guard_counts_a_process_caller():
    assert process_calls("processing.process(receipt_id=1)") == 1 and process_calls("x.save()") == 0


@pytest.mark.srs("AT-PAY-02", "FR-API-24", "FR-PAY-5")
def test_AT_PAY_02_success_shaped_input_to_every_route_leaves_the_payment_pending(probe):
    """Every route in the live resolver gets success-shaped input as a signed-in participant, then as staff
    and
    anonymous; the payment stays PENDING, `on_success` never runs, and no callback or redirect route
    exists."""
    from django.conf import settings

    account = payer()
    client = signed_in(account)
    payment = started(client, stub.make_target(account.pk))
    bodies = [
        {
            "status": "SUCCESS",
            "state": "SUCCESS",
            "payment_id": "pay_forged",
            "razorpay_signature": "x" * 64,
            "paid": True,
        },
        {
            "event": "payment.captured",
            "payload": {"order_id": payment.gateway_order_id, "payment_id": "pay_forged"},
        },
    ]
    routes = walk("tests.security.probe_urls")
    payment_routes = {r.name for r in routes if "/payments" in r.url or "/webhooks" in r.url}
    assert payment_routes == {
        "payments-initiate",
        "payments-detail",
        "payments-webhook",
        # Deliberate addition (4.14b1, FR-ANL-17, OQ-P1 (a)): the Admin route that applies a MISSED
        # capture. It takes a reason only; the service fetches the capture from the gateway.
        "admin-reconciliation-payment-apply",
    }  # no callback, no redirect
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    import json

    for route in routes:
        if "webhooks" in route.url or "probe" in route.url:
            continue
        url = f"/api/payments/{payment.ref}" if route.name == "payments-detail" else route.url
        for method in ALL_METHODS:
            for body in bodies:
                if method in ("GET", "HEAD", "OPTIONS"):
                    client.generic(method, url + "?status=SUCCESS&payment_id=pay_forged")
                else:
                    client.generic(method, url, json.dumps(body), "application/json", HTTP_X_CSRFTOKEN=token)
    payment = refresh(payment)
    assert payment.state == "PENDING" and payment.gateway_payment_id is None
    assert stub.callbacks("success") == [] and Payment.objects.count() == 1
