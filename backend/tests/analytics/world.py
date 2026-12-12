"""TEST-ONLY helpers for the 4.14a1 analytics tests (absolute imports: `from tests.analytics.world import ...`;
`tests/` has no `__init__.py` files).

Worlds are built through the real services and the shared builders of the other apps' tests, so the figures are
checked against what the platform itself writes."""

from __future__ import annotations

import itertools

from apps.accounts.models import Account, Role
from apps.ledger import releasers, sources
from tests.access.helpers import signed_in
from tests.accounts.auth_api import Api, account

sources.register("probe", "A test-only business event")
releasers.register("probe", releasers.default_releaser)

BASE = "/api/admin/analytics"
GROUPS = (
    "registrations",
    "orders",
    "revenue",
    "coins",
    "predictions",
    "vendors",
    "accommodation",
    "accounts",
    "health",
)
_n = itertools.count(1)


def admin_api() -> Api:
    return signed_in(account(role=Role.ADMIN))


def api_for(role: str) -> Api:
    return signed_in(account(role=role))


def fetch(api: Api, path: str, **params) -> dict:
    response = api.client.get(f"{BASE}/{path}", params or {})
    assert response.status_code == 200, response.content
    return response.json()


def group(api: Api, name: str) -> dict:
    return fetch(api, f"dashboard/{name}")


def by_key(body: dict) -> dict:
    return {f["key"]: f for f in body["figures"]}


def value(body: dict, key: str):
    return by_key(body)[key]["value"]


def staff(role: str = Role.ADMIN) -> Account:
    return account(role=role)
