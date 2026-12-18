# ruff: noqa: E501  (long lines in test data)
"""AT-REG-16, FR-REG-33 (slice 4.6d1; plan 4.6d RL-9, section 9, section 13): a participant can never cancel a
registration; only an Admin can, and only through the Admin services and the cancellation jobs.

Three layers, none of which needs the cascade to exist: the route inventory (no route a participant can reach
cancels or ends a registration or an order; the only cancel routes are Admin routes), the methods of the
participant's own routes (read, or the checkout POST, and nothing else), and a source scan of who may call
`cancel_locked`, the one writer of CANCELLED (4.6d RL-9, R-i). The scan is live from today: it refuses any
module outside the named set, so the day 4.6d1 CP-2 adds `cancel_locked` the set is already enforced."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import resolve

from tests.festival.fest_helpers import client_for
from tests.registrations.helpers import make_participant, refused, send
from tests.security.routes import ALL_METHODS, walk

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

APPS = Path(settings.BASE_DIR) / "apps"
# The modules that may define or call `cancel_locked` (R-i): the service that writes CANCELLED, the cascade that
# executes the marker's decision, the 4.6d2 intervention, and 4.6b1's post-marker capture (handover H-h).
CANCEL_LOCKED_MODULES = frozenset(
    {
        "registrations/cancellation.py",
        "registrations/event_cancellation.py",
        "registrations/intervention.py",
        "registrations/confirmation.py",
    }
)
# The participant's own registration routes (4.6a1): reads, and the one checkout POST.
PARTICIPANT_ROUTES = {"registrations", "registration", "orders", "order", "registrations-validate"}
CANCEL_WORDS = ("cancel", "void", "revoke", "withdraw", "unregister")


def _routes():
    return [(route, resolve(route.url, urlconf="config.urls").view_name) for route in walk("config.urls")]


@pytest.mark.srs("AT-REG-16", "FR-REG-33")
def test_every_route_that_cancels_something_is_an_admin_route():
    """The route inventory: a path or name that cancels, voids or withdraws is under `/api/admin/`, with two
    named exceptions that are not registrations (a payment's own cancel is the gateway's webhook, not a route)."""
    offenders = []
    for route, name in _routes():
        text = f"{route.url} {name}".lower()
        if any(word in text for word in CANCEL_WORDS) and not route.url.startswith("/api/admin/"):
            offenders.append((route.url, name))
    assert offenders == []
    # and no registration route gives a participant any method that could cancel
    _participant_methods_are_refused()


@pytest.mark.srs("AT-REG-16", "FR-REG-33", scope="infrastructure")
def test_the_admin_cancel_routes_are_exactly_the_event_and_the_one_registration_ones():
    names = {name for route, name in _routes() if "cancel" in f"{route.url} {name}".lower()}
    # The two coin-request cancels are a requester withdrawing their own pending coin request (4.4b), not a
    # registration; they are Admin routes too (the first test).
    # 4.15b: cancelling a personal-data purge run is not a registration cancel either (Admin only).
    others = {
        "admin-coins-adjustment-cancel",
        "admin-coins-reversal-cancel",
        "admin-privacy-purge-run-cancel",
        # 4.13e: cancelling a cash-record entry (mandatory reason, then a corrected entry) is not a registration cancel.
        "admin-accommodation-cash-cancel",
    }
    assert names - others == {
        "admin-event-cancel",
        "admin-event-cancellation",
        "admin-registration-cancel",  # the registration route, Admin only (the first test checks /api/admin/)
        "admin-team-cancel",  # 4.6d2 whole-team cancel, Admin only
    }
    assert [n for n in names if "order" in n] == []


@pytest.mark.srs("AT-REG-16", "FR-REG-33", scope="infrastructure")
def test_a_participant_has_no_method_but_read_and_checkout_on_the_registration_routes():
    _participant_methods_are_refused()


@pytest.mark.parametrize(
    "method, path",
    [
        ("POST", "/api/registrations/RG-ABCDEFGH/cancel"),
        ("DELETE", "/api/registrations/RG-ABCDEFGH"),
        ("POST", "/api/orders/OR-ABCDEFGH/cancel"),
        ("DELETE", "/api/orders/OR-ABCDEFGH"),
        ("POST", "/api/registrations/cancel"),
    ],
)
def test_the_cancel_urls_a_participant_might_try_do_not_exist(method, path):
    client = client_for(make_participant())
    assert send(client, method, path, {"reason": "I changed my mind."}).status_code in (404, 405)


def test_a_participant_is_refused_the_admin_event_cancellation_with_403():
    client = client_for(make_participant())
    for method, path in (("POST", "/api/admin/events/1/cancel"), ("GET", "/api/admin/events/1/cancellation")):
        body = refused(send(client, method, path, {"dry_run": True}), 403, "FORBIDDEN")
        assert body["ok"] is False


def _module_of(path: Path) -> str:
    return path.relative_to(APPS).as_posix()


def _mentions_cancel_locked(tree: ast.AST) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == "cancel_locked":
            lines.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr == "cancel_locked":
            lines.append(node.lineno)
        elif isinstance(node, ast.Name) and node.id == "cancel_locked":
            lines.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and any(alias.name == "cancel_locked" for alias in node.names):
            lines.append(node.lineno)
    return lines


@pytest.mark.srs("AT-REG-16", "FR-REG-33", scope="infrastructure")
def test_cancel_locked_is_defined_and_called_only_from_the_admin_services_and_the_jobs():
    offenders = {}
    for path in APPS.rglob("*.py"):
        module = _module_of(path)
        if "/migrations/" in module or module in CANCEL_LOCKED_MODULES:
            continue
        lines = _mentions_cancel_locked(ast.parse(path.read_text(encoding="utf-8")))
        if lines:
            offenders[module] = lines
    assert offenders == {}


def test_the_scan_sees_a_planted_call(tmp_path):
    """The scan is not vacuous: it finds a call, a definition, an attribute use and an import."""
    sample = ast.parse(
        "from x import cancel_locked\n"
        "def cancel_locked(): ...\n"
        "def f(m):\n"
        "    m.cancel_locked()\n"
        "    cancel_locked()\n"
    )
    assert _mentions_cancel_locked(sample) == [1, 2, 4, 5]


def _participant_methods_are_refused() -> None:
    participant = make_participant()
    client = client_for(participant)
    for route, name in _routes():
        if name not in PARTICIPANT_ROUTES:
            continue
        for method in ALL_METHODS:
            if method in ("HEAD", "OPTIONS"):
                continue
            is_read = method == "GET"
            is_checkout = method == "POST" and name in {"registrations", "registrations-validate"}
            if is_read or is_checkout:
                continue
            response = send(client, method, route.url, {})
            assert response.status_code == 405, (route.url, method, response.status_code)
