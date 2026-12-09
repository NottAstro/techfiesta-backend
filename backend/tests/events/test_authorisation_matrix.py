# ruff: noqa: S101  (test assertions)
"""Every events route against the seven roles and an anonymous caller (plan §6.1, §12 "Authorisation"; E-11,
E-23; SD-103 O-2). An Admin is never refused; every other role is 403 FORBIDDEN, except that an Event
Coordinator who is not assigned to an event reaches only their own (here: empty) list; anonymous is 401."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from tests.events.helpers import (
    EVENTS,
    EXHIBITS,
    admin_client,
    client_for,
    create_event,
    event_url,
    exhibit,
    make_account,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

NON_ADMIN_ROLES = [r for r in Role.values if r != Role.ADMIN]


def _routes(
    event_id: int, exhibit_id: int, assignment_id: int, account_id: int
) -> list[tuple[str, str, dict | None]]:
    ev = f"{EVENTS}/{event_id}"
    ex = f"{EXHIBITS}/{exhibit_id}"
    return [
        ("GET", EXHIBITS, None),
        ("POST", EXHIBITS, {}),
        ("GET", ex, None),
        ("PATCH", ex, {}),
        ("POST", f"{ex}/archive", {}),
        ("POST", f"{ex}/restore", {}),
        ("GET", EVENTS, None),
        ("POST", EVENTS, {}),
        ("GET", ev, None),
        ("PATCH", ev, {}),
        ("PUT", f"{ev}/schedule", {"version": 1, "slots": []}),
        ("POST", f"{ev}/transition", {}),
        ("POST", f"{ev}/archive", {}),
        ("POST", f"{ev}/restore", {}),
        ("GET", f"{ev}/blockers", None),
        ("GET", f"{ev}/staff", None),
        ("POST", f"{ev}/staff", {"account_id": account_id}),
        ("POST", f"{ev}/staff/{assignment_id}/remove", {}),
    ]


@pytest.fixture
def world():
    admin = admin_client()
    event = create_event(admin)
    volunteer = make_account(Role.VOLUNTEER)
    assignment = send(admin, "POST", event_url(event["id"], "/staff"), {"account_id": volunteer.pk}).json()[
        "assignment"
    ]
    return admin, event, exhibit(admin), assignment, volunteer.pk


def _forbidden(response) -> bool:
    return response.status_code == 403 and response.json()["code"] == "FORBIDDEN"


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
@pytest.mark.parametrize("role", NON_ADMIN_ROLES)
def test_every_route_refuses_every_role_but_an_admin_and_the_coordinators_own_list(world, role):
    """Mutation caught: widen a capability (a Coordinator could then PATCH or transition an event)."""
    admin, event, parent, assignment, account_id = world
    client = client_for(make_account(role))
    for method, url, body in _routes(event["id"], parent["id"], assignment["assignment_id"], account_id):
        response = send(client, method, url, body)
        own_list = role == Role.EVENT_COORDINATOR and (method, url) == ("GET", EVENTS)
        if own_list:
            assert response.status_code == 200 and response.json()["count"] == 0, (method, url)
        else:
            assert _forbidden(response), (role, method, url, response.status_code)


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_an_admin_is_never_refused_on_any_events_route(world):
    admin, event, parent, assignment, account_id = world
    for method, url, body in _routes(event["id"], parent["id"], assignment["assignment_id"], account_id):
        response = send(admin, method, url, body)
        assert response.status_code not in (401, 403), (method, url, response.status_code)


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_an_anonymous_caller_is_401_on_every_events_route(world):
    _, event, parent, assignment, account_id = world
    anonymous = client_for()
    for method, url, body in _routes(event["id"], parent["id"], assignment["assignment_id"], account_id):
        response = send(anonymous, method, url, body)
        assert response.status_code == 401, (method, url)
        if method != "HEAD":
            assert response.json()["code"] == "AUTHENTICATION_REQUIRED", (method, url)


NO_EVENTS_CAPABILITY = [
    Role.PARTICIPANT,
    Role.VENDOR,
    Role.VOLUNTEER,
    Role.COIN_MANAGER,
    Role.SIDEQUEST_MANAGER,
]


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
@pytest.mark.parametrize("role", NO_EVENTS_CAPABILITY)
def test_options_is_refused_like_the_route_itself(world, role):
    """4.3 security review L-2 (deny by default). OPTIONS on a route with no GET (schedule, transition,
    archive, restore, staff removal) follows the route's own capability. Mutation caught: map OPTIONS to GET
    only (a signed-in Participant would get 200 and the route's metadata)."""
    admin, event, parent, assignment, account_id = world
    client = client_for(make_account(role))
    urls = {url for _, url, _ in _routes(event["id"], parent["id"], assignment["assignment_id"], account_id)}
    for url in sorted(urls):
        assert _forbidden(send(client, "OPTIONS", url, None)), (role, url)
        assert send(admin, "OPTIONS", url, None).status_code == 200, url
