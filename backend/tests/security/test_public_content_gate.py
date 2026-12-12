# ruff: noqa: S101  (test assertions)
"""SD-103 O-1 (4.1 S-8): a signed-in `PENDING_OTP`, `PENDING_APPROVAL` or `REJECTED` session calling
`GET /api/fest` is answered exactly as an anonymous caller; accounts in a security state stay refused
(FR-RBAC-14p, I-4). The SD-26 eight-name set is unchanged (test_security_gate.py still pins it).

Deliberate change (4.2a plan §12.1, CS-8): the public set holds five names (the festival route, the three
content lists and the image route), and every assertion below loops over each of them.

Deliberate change (4.2b plan §10.1, EF-1, SD-103 O-1): the set holds eight names (the three event routes join
it). An autouse fixture adds one PUBLISHED and one DRAFT event through the ORM (never an Admin client, so no
session or audit row is made), and the event detail path names the PUBLISHED one."""

from __future__ import annotations

import itertools

import pytest
from django.test import Client

from apps.accounts.middleware import (
    ACCOUNT_STATE_ALLOWED_VIEWS,
    PUBLIC_CONTENT_VIEWS,
    SECURITY_STATE_ALLOWED_VIEWS,
)
from apps.accounts.models import Account, AccountSession, AccountState, ParticipantType, Role, SecurityState
from apps.festival.models import Campus
from tests.events.public_helpers import make_event

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

FEST = "/api/fest"
# CS-8: every public-content route, by URL name. The image name is a well-formed one that stores nothing, so
# the route answers 404 to everyone (a hidden image and an unknown one cannot be told apart).
ROUTES = {
    "public-fest": FEST,
    "public-sponsors": "/api/sponsors",
    "public-speakers": "/api/speakers",
    "public-faq": "/api/faq",
    "public-content-image": "/api/content/images/" + "0" * 32 + ".png",
    # 4.2b (plan §10.1, EF-1): the three event routes. The detail names the PUBLISHED fixture event.
    "public-events": "/api/events",
    "public-event": "/api/events/gate-open-quiz",
    "public-schedule": "/api/schedule",
    # 4.7b1 (plan 8): the active announcements. 8 -> 9 public-content names.
    "public-announcements": "/api/announcements",
}
DRAFT_DETAIL = "/api/events/gate-draft-event"
PATHS = list(ROUTES.values())
_ids = itertools.count(1)


def _account(role: str = Role.PARTICIPANT) -> Account:
    n = next(_ids)
    participant = role == Role.PARTICIPANT
    return Account.objects.create_account(
        f"gate{n}@example.com",
        password="correct horse battery staple",
        full_name="Gate Tester",
        role=role,
        participant_type=ParticipantType.EXTERNAL if participant else ParticipantType.STAFF,
        state=AccountState.ACTIVE,
        unique_user_id=f"TF26-{7000 + n:08d}" if participant else None,
    )


def _signed_in(account: Account, **state) -> Client:
    client = Client()
    assert client.post("/probe/sign-in", {"account": account.pk}).status_code == 200
    if state:
        Account.objects.filter(pk=account.pk).update(**state)
    return client


def _body(response) -> dict:
    return response.json()


@pytest.fixture(autouse=True)
def _a_campus():
    Campus.objects.create(name="Test Campus A")


@pytest.fixture(autouse=True)
def _events():
    """4.2b (plan §10.1): one PUBLISHED and one DRAFT event, by the ORM, so the event routes answer from
    real rows and a DRAFT is present throughout (L-4: no Admin client, so session counts are unchanged)."""
    make_event("Gate Open Quiz", "gate-open-quiz")
    make_event("Gate Draft Event", "gate-draft-event", state="DRAFT")


# 4.2b (plan §10.1): renamed from "..._five_routes_..."; the set held eight names; 4.7b1 adds the ninth.
def test_the_public_content_set_is_exactly_the_nine_routes_and_the_sd_26_set_is_untouched():
    assert PUBLIC_CONTENT_VIEWS == set(ROUTES)
    for name in ROUTES:
        assert name not in ACCOUNT_STATE_ALLOWED_VIEWS  # SD-26 keeps exactly its eight names
        assert name not in SECURITY_STATE_ALLOWED_VIEWS  # I-4: the security-state allowlist is unchanged
    assert len(ACCOUNT_STATE_ALLOWED_VIEWS) == 8


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize(
    "state", [AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL, AccountState.REJECTED]
)
def test_o_1_a_pending_or_rejected_session_gets_the_anonymous_answer(state, path):
    """Mutation: leave one route out of `PUBLIC_CONTENT_VIEWS` (the account-state step refuses it)."""
    anonymous = Client().get(path)
    signed_in = _signed_in(_account(), state=state).get(path)
    assert signed_in.status_code == anonymous.status_code
    assert signed_in.status_code in (200, 404)  # 404: the image route, with nothing stored under the name
    assert _body(signed_in) == _body(anonymous)
    assert signed_in.get("ETag") == anonymous.get("ETag")  # status, body and ETag match (5.5)
    assert AccountSession.objects.count() == 1  # the pending session was kept, not ended


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize(
    "state", [AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL, AccountState.REJECTED]
)
def test_o_1_a_pending_session_gets_the_anonymous_404_for_a_draft_event(state):
    """4.2b EF-2: a DRAFT event is the unknown-slug 404 for everyone, a pending session included.

    Mutation caught: a pending session shown the draft, or refused 403 instead of answered as anonymous."""
    anonymous = Client().get(DRAFT_DETAIL)
    signed_in = _signed_in(_account(), state=state).get(DRAFT_DETAIL)
    assert anonymous.status_code == signed_in.status_code == 404
    assert _body(signed_in) == _body(anonymous) and _body(anonymous)["code"] == "NOT_FOUND"
    assert AccountSession.objects.count() == 1


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("role", Role.values)
def test_an_active_account_of_every_role_gets_the_same_answer(role, path):
    anonymous = Client().get(path)
    response = _signed_in(_account(role)).get(path)
    assert response.status_code == anonymous.status_code and _body(response) == _body(anonymous)
    assert response.get("ETag") == anonymous.get("ETag")


@pytest.mark.srs("FR-RBAC-14p", scope="infrastructure")
@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("security", [SecurityState.MUST_CHANGE_PASSWORD, SecurityState.FORCE_PASSWORD_RESET])
@pytest.mark.parametrize("role", [Role.PARTICIPANT, Role.VOLUNTEER, Role.ADMIN])
def test_a_security_state_is_still_refused_on_the_public_route(security, role, path):
    """I-4. Mutation: put a public route in the security-state allowlist."""
    response = _signed_in(_account(role), security_state=security).get(path)
    assert response.status_code == 403
    assert _body(response)["code"] == "PASSWORD_CHANGE_REQUIRED"


@pytest.mark.srs("FR-RBAC-14p", scope="infrastructure")
@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("state", [AccountState.PENDING_OTP, AccountState.REJECTED])
def test_a_security_state_wins_over_a_pending_account_state(state, path):
    client = _signed_in(
        _account(), state=state, security_state=SecurityState.FORCE_PASSWORD_RESET
    )  # SD-25: security state first
    assert _body(client.get(path))["code"] == "PASSWORD_CHANGE_REQUIRED"


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("path", PATHS)
def test_a_suspended_account_loses_its_session_and_is_refused(path):
    client = _signed_in(_account(), state=AccountState.SUSPENDED)
    response = client.get(path)
    assert response.status_code == 403 and _body(response)["code"] == "ACCOUNT_NOT_ACTIVE"
    assert not AccountSession.objects.exists()  # destructive, as before


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("path", PATHS)
def test_a_pending_password_setup_account_is_refused_401(path):
    client = _signed_in(_account(Role.VOLUNTEER), security_state=SecurityState.PENDING_PASSWORD_SETUP)
    response = client.get(path)
    assert response.status_code == 401 and _body(response)["code"] == "PASSWORD_SETUP_PENDING"
    assert not AccountSession.objects.exists()


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize(
    "state", [AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL, AccountState.REJECTED]
)
def test_a_pending_session_is_still_refused_everywhere_else(state):
    """The exception is confined to the public content set."""
    client = _signed_in(_account(), state=state)
    for path in ("/api/admin/config", "/api/admin/campuses", "/api/health"):
        response = client.get(path)
        assert response.status_code == 403, path
        assert _body(response)["code"] in {"ACCOUNT_NOT_ACTIVE", "APPROVAL_PENDING", "APPROVAL_REJECTED"}


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize(
    "state", [AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL, AccountState.REJECTED]
)
@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("method", ["OPTIONS", "POST", "PUT", "PATCH", "DELETE"])
def test_only_reads_of_public_content_pass_the_account_state_step(state, method, path):
    """TD-38: the exception covers GET and HEAD only; any other method keeps the state's refusal.

    Mutation caught: dropping the method condition (the request would reach the view and answer 405, or the
    OPTIONS metadata, instead of the account-state refusal)."""
    client = _signed_in(_account(), state=state)
    head = client.head(path)
    assert head.status_code == Client().head(path).status_code != 403  # HEAD is answered as for anonymous
    response = client.generic(method, path)
    assert response.status_code == 403
    assert _body(response)["code"] in {"ACCOUNT_NOT_ACTIVE", "APPROVAL_PENDING", "APPROVAL_REJECTED"}
