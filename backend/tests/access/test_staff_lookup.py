"""N-8 / TD-25: `GET /api/admin/accounts/lookup`, the in-authority staff lookup for PROCTOR grantors."""

from __future__ import annotations

from urllib.parse import quote

import pytest

from apps.accounts.models import Account, AccountState, Role, SecurityState
from tests.access.helpers import assigned_sidequest_event, do_grant, signed_in
from tests.accounts.auth_api import Api, account

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-RBAC-8", "FR-RBAC-3d", scope="infrastructure"),
]

URL = "/api/admin/accounts/lookup"
ADMIN, COIN, SQM, EC, VOL, VENDOR, PART = (
    Role.ADMIN,
    Role.COIN_MANAGER,
    Role.SIDEQUEST_MANAGER,
    Role.EVENT_COORDINATOR,
    Role.VOLUNTEER,
    Role.VENDOR,
    Role.PARTICIPANT,
)


def named(name: str, **kwargs) -> Account:
    person = account(**kwargs)
    Account.objects.filter(pk=person.pk).update(full_name=name)
    person.refresh_from_db()
    return person


def search(api: Api, q: str | None):
    return api.get(URL if q is None else f"{URL}?q={q}")


def literal(api: Api, text: str):
    return search(api, quote(text, safe=""))


def ids(response) -> list[int]:
    assert response.status_code == 200, response.content
    return [row["id"] for row in response.json()["results"]]


@pytest.fixture
def people():
    """One of each kind, all named 'Zed ...' so one query reaches them."""
    return {
        "admin": named("Zed Admin", role=ADMIN),
        "other_admin": named("Zed Admin Two", role=ADMIN),
        "sqm": named("Zed Sqm", role=SQM),
        "ec": named("Zed Ec", role=EC),
        "ec_two": named("Zed Ec Two", role=EC),
        "ec_suspended": named("Zed Ec Susp", role=EC, state=AccountState.SUSPENDED),
        "sqm_suspended": named("Zed Sqm Susp", role=SQM, state=AccountState.SUSPENDED),
        "vol": named("Zed Vol", role=VOL),
        "vol_setup": named("Zed Vol Setup", role=VOL, security=SecurityState.MUST_CHANGE_PASSWORD),
        "vol_suspended": named("Zed Vol Susp", role=VOL, state=AccountState.SUSPENDED),
        "coin": named("Zed Coin", role=COIN),
        "vendor": named("Zed Vendor", role=VENDOR),
        "part": named("Zed Part", role=PART),
    }


@pytest.mark.parametrize("role", [ADMIN, SQM, EC])
def test_grantor_roles_are_admitted(role):
    assert search(signed_in(account(role=role)), "zz").status_code == 200


@pytest.mark.parametrize("role", [VOL, COIN, VENDOR, PART])
def test_other_roles_are_forbidden(role):
    response = search(signed_in(account(role=role)), "zz")
    assert (response.status_code, response.json()["code"]) == (403, "FORBIDDEN")


def test_anonymous_is_refused():
    assert search(Api(), "zz").status_code == 401


@pytest.mark.parametrize("q", [None, "", "%20a%20", "a", "x" * 101])
def test_q_is_validated(q):
    response = search(signed_in(account(role=ADMIN)), q)
    assert (response.status_code, response.json()["code"]) == (400, "VALIDATION_FAILED")
    assert "q" in response.json()["errors"]


def test_q_is_trimmed_and_100_characters_is_allowed():
    api = signed_in(account(role=ADMIN))
    assert search(api, "x" * 100).status_code == 200
    assert search(api, "%20%20zz%20%20").status_code == 200


def test_admin_sees_every_proctor_eligible_account_and_no_admin(people):
    api = signed_in(people["admin"])
    body = search(api, "zed").json()
    assert {row["id"] for row in body["results"]} == {people[k].pk for k in ("sqm", "ec", "ec_two", "vol")}
    roles = {row["role"] for row in body["results"]}
    assert ADMIN not in roles  # no Admin, the caller or another, can hold PROCTOR


def test_sidequest_manager_sees_eligible_holders_but_not_self(people):
    api = signed_in(people["sqm"])
    assert set(ids(search(api, "zed"))) == {people[k].pk for k in ("ec", "ec_two", "vol")}


def test_event_coordinator_sees_approved_volunteers_only_never_another_coordinator(people):
    api = signed_in(people["ec"])
    assert ids(search(api, "zed")) == [people["vol"].pk]


@pytest.mark.parametrize("caller", ["admin", "sqm", "ec"])
def test_suspended_accounts_never_appear(people, caller):
    found = set(ids(search(signed_in(people[caller]), "zed")))
    hidden = {people[k].pk for k in ("ec_suspended", "sqm_suspended", "vol_suspended", "vol_setup")}
    assert not found & hidden


def test_percent_and_underscore_match_literally():
    caller = signed_in(account(role=ADMIN))
    pct = named("Odd %% Name", role=VOL)
    named("Odd Name", role=VOL)
    under = named("a_b Person", role=VOL)
    named("aXb Person", role=VOL)
    assert ids(literal(caller, "%%")) == [pct.pk]
    assert ids(literal(caller, "a_b")) == [under.pk]


@pytest.mark.parametrize("grantor", ["admin", "sqm", "ec"])
def test_lookup_agrees_with_the_grant_endpoint(people, grantor):
    """Everything the lookup returns can be granted PROCTOR; accounts it omits are refused by the grant."""
    api = signed_in(people[grantor])
    returned = set(ids(search(api, "zed")))
    assert returned
    # 4.3 CP-6 deliberate change (SD-106 (5), TD-38 pattern): an Event Coordinator's PROCTOR grant is always
    # scoped to an event the Coordinator is assigned to; the lookup's eligibility rule is unchanged.
    scope = {}
    if grantor == "ec":
        event = assigned_sidequest_event(people[grantor])
        scope = {"scope": {"type": "EVENT", "event_id": event.pk}}
    for pk in sorted(returned):
        response = do_grant(api, Account.objects.get(pk=pk), **scope)
        assert response.status_code == 201, (grantor, pk, response.content)
    for key in ("vol_setup", "vol_suspended", "ec_suspended", "sqm_suspended", "coin", "vendor", "part"):
        if people[key].pk in returned:
            continue
        response = do_grant(api, people[key], **scope)
        assert response.status_code in (400, 403), (grantor, key, response.status_code)


def test_refusal_message_for_other_roles_names_the_lookup():
    response = search(signed_in(account(role=VOL)), "zz")
    assert response.json()["message"] == (
        "Only Admins, SideQuest Managers and Event Coordinators can look up staff accounts."
    )


def test_matching_is_by_name_or_email_and_case_insensitive():
    caller = signed_in(account(role=ADMIN))
    target = named("Priya Nair", role=VOL)
    Account.objects.filter(pk=target.pk).update(email="priya.nair@example.com")
    assert ids(search(caller, "PRIYA")) == [target.pk]
    assert ids(search(caller, "nAiR")) == [target.pk]
    assert ids(search(caller, "Priya.Nair@EXAMPLE")) == [target.pk]
    assert ids(search(caller, "nomatchzzz")) == []


def test_ordering_is_by_name_then_id():
    caller = signed_in(account(role=ADMIN))
    b = named("Ord Bravo", role=VOL)
    a2 = named("Ord Alpha", role=VOL)
    a1 = named("Ord Alpha", role=VOL)
    assert ids(search(caller, "Ord")) == sorted([a1.pk, a2.pk]) + [b.pk]


def test_results_are_capped_at_twenty_and_flagged_truncated():
    caller = signed_in(account(role=ADMIN))
    for i in range(21):
        named(f"Cap Person {i:02d}", role=VOL)
    body = search(caller, "Cap Person").json()
    assert len(body["results"]) == 20
    assert body["truncated"] is True
    assert [r["name"] for r in body["results"]] == [f"Cap Person {i:02d}" for i in range(20)]


def test_exactly_twenty_is_not_truncated():
    caller = signed_in(account(role=ADMIN))
    for i in range(20):
        named(f"Exact Person {i:02d}", role=VOL)
    body = search(caller, "Exact Person").json()
    assert (len(body["results"]), body["truncated"]) == (20, False)


def test_response_shape_is_minimal(people):
    body = search(signed_in(people["admin"]), "zed").json()
    assert set(body) == {"ok", "results", "truncated"}
    assert body["ok"] is True and body["truncated"] is False
    assert body["results"]
    for row in body["results"]:
        assert set(row) == {"id", "name", "role", "email"}
    row = next(r for r in body["results"] if r["id"] == people["vol"].pk)
    assert row == {
        "id": people["vol"].pk,
        "name": "Zed Vol",
        "role": VOL,
        "email": people["vol"].email,
    }
