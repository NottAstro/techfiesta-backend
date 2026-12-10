"""TEST-ONLY helpers for the authentication API: a CSRF-enforcing client that behaves like Team A's frontend.

It first calls `GET /api/auth/me` (which issues the CSRF cookie, I-3) and then sends JSON with `X-CSRFToken`.
"""

from __future__ import annotations

import itertools
import re

from django.conf import settings
from django.core import mail
from django.test import Client

from apps.accounts.models import Account, AccountState, ParticipantType, Role, SecurityState
from apps.festival.models import Campus

TEST_CAMPUS = "Test Campus North"  # neutral, test-only (SD-13): never a real NMIMS campus list
PASSWORD = "correct horse battery staple"
_n = itertools.count(1)


class Api:
    def __init__(self) -> None:
        self.client = Client(enforce_csrf_checks=True)
        self.client.get("/api/auth/me")  # the CSRF cookie (I-3)

    @property
    def token(self) -> str:
        return self.client.cookies[settings.CSRF_COOKIE_NAME].value

    def post(self, url: str, body: dict | None = None, *, csrf: bool = True, **extra):
        headers = {"HTTP_X_CSRFTOKEN": self.token} if csrf else {}
        return self.client.post(url, body or {}, content_type="application/json", **headers, **extra)

    def get(self, url: str, **extra):
        return self.client.get(url, **extra)

    def login(self, identifier: str, password: str = PASSWORD, **extra):
        return self.post("/api/auth/login", {"id": identifier, "password": password}, **extra)

    @property
    def session_key(self) -> str | None:
        cookie = self.client.cookies.get(settings.SESSION_COOKIE_NAME)
        return cookie.value if cookie and cookie.value else None


def campus(name: str = TEST_CAMPUS) -> Campus:
    return Campus.objects.get_or_create(name=name)[0]


def nmims_body(**overrides) -> dict:
    n = next(_n)
    body = {
        "name": "Asha Verma",
        "email": f"asha{n}@nmims.test",
        "sap": f"{70000000 + n}",
        "phone": "9876543210",
        "campus": TEST_CAMPUS,
        "campusOther": "",
        "program": "B.Tech",
        "year": "2",
        "password": PASSWORD,
        "consent": True,
    }
    body.update(overrides)
    return body


def account(
    *,
    role: str = Role.PARTICIPANT,
    state: str = AccountState.ACTIVE,
    security: str = SecurityState.NONE,
    sap: str | None = None,
    password: str = PASSWORD,
) -> Account:
    n = next(_n)
    participant = role == Role.PARTICIPANT
    return Account.objects.create_account(
        f"user{n}@example.com",
        password=password,
        full_name="Test Person",
        role=role,
        participant_type=(ParticipantType.NMIMS if sap else ParticipantType.EXTERNAL)
        if participant
        else ParticipantType.STAFF,
        state=state,
        security_state=security,
        sap_id=sap,
        unique_user_id=f"TF26-{n:08d}"
        if participant and state in (AccountState.ACTIVE, AccountState.SUSPENDED)
        else None,
    )


def last_code() -> str:
    return re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)


def refused(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    return body
