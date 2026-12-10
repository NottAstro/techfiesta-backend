# ruff: noqa: S101  (test assertions)
"""The campus and event-category admin routes (4.1 plan 5.4, 5.5, S-10, DP-16, TB-36).

The same behaviour is asserted for both lists. Authorisation: `CONFIGURE_PLATFORM` (Admin only)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.festival.models import Campus, EventCategory
from tests.festival.fest_helpers import (
    CAMPUSES,
    CATEGORIES,
    admin_client,
    client_for,
    make_account,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

LISTS = [
    pytest.param(CAMPUSES, "campus", Campus, id="campuses"),
    pytest.param(CATEGORIES, "category", EventCategory, id="categories"),
]
NON_ADMIN_ROLES = [r for r in Role.values if r != Role.ADMIN]


def _create(client, url, name="Test Entry", **extra):
    return send(client, "POST", url, {"name": name, "reason": "Add", **extra})


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
@pytest.mark.parametrize(("url", "key", "model"), LISTS)
def test_an_admin_creates_lists_and_edits_entries(url, key, model):
    client = admin_client()
    created = _create(client, url, "  Test Entry ", display_order=3)
    assert created.status_code == 201, created.content
    entry = created.json()[key]
    assert (entry["name"], entry["display_order"], entry["is_active"]) == ("Test Entry", 3, True)
    assert set(entry) == {"id", "name", "display_order", "is_active", "created_at", "updated_at"}
    assert model.objects.get(pk=entry["id"]).name == "Test Entry"

    patched = send(
        client, "PATCH", f"{url}/{entry['id']}", {"name": "Renamed", "display_order": 1, "reason": "Edit"}
    )
    assert patched.status_code == 200, patched.content
    assert patched.json()[key]["name"] == "Renamed" and patched.json()[key]["display_order"] == 1

    listed = client.get(url).json()
    assert listed["ok"] is True and listed["count"] == 1
    assert [r["id"] for r in listed["results"]] == [entry["id"]]


@pytest.mark.parametrize(("url", "key", "model"), LISTS)
def test_the_list_is_ordered_filtered_and_paginated(url, key, model):
    client = admin_client()
    model.objects.create(name="Gamma", display_order=1)
    model.objects.create(name="Alpha", display_order=1)
    model.objects.create(name="Beta", display_order=0, is_active=False)
    names = lambda r: [e["name"] for e in r.json()["results"]]  # noqa: E731
    assert names(client.get(url)) == ["Beta", "Alpha", "Gamma"]
    assert names(client.get(url, {"active": "true"})) == ["Alpha", "Gamma"]
    assert names(client.get(url, {"active": "false"})) == ["Beta"]
    page = client.get(url, {"page_size": 2}).json()
    assert (page["count"], len(page["results"])) == (3, 2) and page["next"]
    refused(client.get(url, {"active": "maybe"}))


@pytest.mark.parametrize(("url", "key", "model"), LISTS)
def test_there_is_no_delete_an_entry_is_only_deactivated(url, key, model):
    """DP-16. Mutation: add a DELETE handler."""
    client = admin_client()
    entry = _create(client, url).json()[key]
    assert send(client, "DELETE", f"{url}/{entry['id']}").status_code == 405
    off = send(client, "PATCH", f"{url}/{entry['id']}", {"is_active": False, "reason": "Withdrawn"})
    assert off.json()[key]["is_active"] is False and model.objects.filter(pk=entry["id"]).exists()
    send(client, "PATCH", f"{url}/{entry['id']}", {"is_active": True, "reason": "Back"})
    assert model.objects.get(pk=entry["id"]).is_active is True


@pytest.mark.parametrize(("url", "key", "model"), LISTS)
@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"name": ""}, "name"),
        ({"name": "   "}, "name"),
        ({"name": "x" * 101}, "name"),
        ({"name": "bad\x07name"}, "name"),
        ({"name": 5}, "name"),
        ({"name": None}, "name"),
        ({"name": "A", "display_order": -1}, "display_order"),
        ({"name": "A", "display_order": 100_001}, "display_order"),
        ({"name": "A", "display_order": "3"}, "display_order"),
        ({"name": "A", "display_order": True}, "display_order"),
        ({"name": "A", "is_active": True}, "is_active"),  # not a create field
        ({"name": "A", "colour": "red"}, "colour"),
        ({"name": "A", "reason": ""}, "reason"),
        ({"name": "A", "reason": "x" * 2001}, "reason"),
        ({"reason": "no name"}, "name"),
    ],
)
def test_a_create_refuses_invalid_input_by_field(url, key, model, body, field):
    client = admin_client()
    payload = {"reason": "Add", **body}
    body_out = refused(send(client, "POST", url, payload))
    assert field in body_out["errors"], body_out
    assert not model.objects.exists()


@pytest.mark.parametrize(("url", "key", "model"), LISTS)
def test_an_edit_refuses_invalid_input_and_no_op(url, key, model):
    client = admin_client()
    entry = _create(client, url, "Keep").json()[key]
    path = f"{url}/{entry['id']}"
    for body, field in [
        ({"is_active": "yes"}, "is_active"),
        ({"is_active": None}, "is_active"),
        ({"display_order": 1.5}, "display_order"),
        ({"name": ""}, "name"),
        ({"colour": 1}, "colour"),
        ({}, "reason"),
    ]:
        assert (
            field
            in refused(send(client, "PATCH", path, {"reason": "x", **body} if body != {} else {}))["errors"]
        )
    noop = refused(send(client, "PATCH", path, {"reason": "same", "name": "Keep", "display_order": 0}))
    assert noop["errors"] == {} and "changes nothing" in noop["message"]
    assert model.objects.get(pk=entry["id"]).name == "Keep"


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
@pytest.mark.parametrize(("url", "key", "model"), LISTS)
def test_a_name_is_unique_ignoring_case_on_create_and_rename(url, key, model):
    client = admin_client()
    _create(client, url, "Test Entry")
    assert refused(_create(client, url, "TEST entry"))["errors"] == {"name": "That name is already in use."}
    # "Second Entry", not "Other": a campus may not be called "Other" (OD-14, test_campus_other_reserved.py).
    other = _create(client, url, "Second Entry").json()[key]
    clash = send(client, "PATCH", f"{url}/{other['id']}", {"name": " test ENTRY ", "reason": "x"})
    assert refused(clash)["errors"] == {"name": "That name is already in use."}
    own = send(client, "PATCH", f"{url}/{other['id']}", {"name": "SECOND ENTRY", "reason": "case only"})
    assert own.status_code == 200  # a case-only change of its own name is allowed
    assert model.objects.count() == 2


@pytest.mark.parametrize(("url", "key", "model"), LISTS)
def test_an_unknown_id_is_a_404(url, key, model):
    client = admin_client()
    refused(send(client, "PATCH", f"{url}/99999", {"name": "x", "reason": "x"}), 404, "NOT_FOUND")


# --- Authorisation (FR-RBAC-3) ------------------------------------------------------------------------------


def _routes():
    for base in (CAMPUSES, CATEGORIES):
        yield "GET", base, None
        yield "POST", base, {"name": "N", "reason": "x"}
        yield "PATCH", f"{base}/1", {"name": "N", "reason": "x"}


@pytest.mark.srs("FR-RBAC-3")
@pytest.mark.parametrize("role", NON_ADMIN_ROLES)
def test_every_non_admin_role_is_forbidden_on_every_list_route_and_nothing_changes(role):
    client = client_for(make_account(role))
    audits = AuditLog.objects.count()
    for method, url, body in _routes():
        refused(send(client, method, url, body), 403, "FORBIDDEN")
    assert not Campus.objects.exists() and not EventCategory.objects.exists()
    assert AuditLog.objects.count() == audits


@pytest.mark.srs("FR-RBAC-3")
def test_an_anonymous_caller_must_sign_in_on_every_list_route():
    client = client_for()
    for method, url, body in _routes():
        refused(send(client, method, url, body), 401, "AUTHENTICATION_REQUIRED")


def test_a_demoted_admin_is_refused_on_the_next_request():
    admin = make_account(Role.ADMIN)
    client = client_for(admin)
    assert client.get(CAMPUSES).status_code == 200
    type(admin).objects.filter(pk=admin.pk).update(role=Role.VOLUNTEER)
    refused(client.get(CAMPUSES), 403, "FORBIDDEN")


def test_a_post_without_a_csrf_token_is_refused():
    client = admin_client()
    response = client.post(CAMPUSES, {"name": "N", "reason": "x"}, content_type="application/json")
    refused(response, 403, "FORBIDDEN")
    assert not Campus.objects.exists()


def test_the_generic_list_service_refuses_any_model_but_the_two_lists():
    """TD-38: `create_entry`/`update_entry` construct `model(...)`; only Campus and EventCategory may be
    passed, so the generic path can never make an Account (the creation-call registry lists it on that
    basis)."""
    import uuid

    from apps.accounts.models import Account
    from apps.festival import catalogue

    for call in (
        lambda: catalogue.create_entry(
            Account, name="x", reason="r", actor=None, correlation_id=uuid.uuid4()
        ),
        lambda: catalogue.update_entry(
            Account, 1, changes={}, reason="r", actor=None, correlation_id=uuid.uuid4()
        ),
    ):
        with pytest.raises(TypeError, match="not an Admin-maintained list"):
            call()
    assert not Account.objects.exists()
