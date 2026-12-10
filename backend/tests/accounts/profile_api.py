"""TEST-ONLY helpers for the profile endpoints (Phase 2 Task 12)."""

from __future__ import annotations

from apps.accounts.models import Account
from apps.festival.models import Campus
from tests.accounts.auth_api import Api, account, campus

PROFILE = "/api/auth/profile"
VERIFY = "/api/auth/otp/verify"


def campus_named(name: str) -> Campus:
    return campus(name)


def patch(api: Api, body: dict, *, csrf: bool = True):
    headers = {"HTTP_X_CSRFTOKEN": api.token} if csrf else {}
    return api.client.patch(PROFILE, body, content_type="application/json", **headers)


def student(**kwargs) -> Account:
    """An active NMIMS student with a campus."""
    person = account(sap=kwargs.pop("sap", "70011112222"), **kwargs)
    Account.objects.filter(pk=person.pk).update(
        campus=campus(), full_name="Asha Verma", mobile="9876543210", programme="B.Tech", year_of_study="2"
    )
    return Account.objects.get(pk=person.pk)


def signed_in(person: Account) -> Api:
    api = Api()
    assert api.login(person.email).status_code == 200
    return api
