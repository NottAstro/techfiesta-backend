"""TEST-ONLY helpers for the 4.1 festival-configuration API tests.

Requests go through the real middleware with CSRF enforced and a real session (`tests.security.probe_urls`
supplies the sign-in probe; use `pytest.mark.urls("tests.security.probe_urls")` in the module).
"""

from __future__ import annotations

import itertools
import json

from django.conf import settings
from django.test import Client

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog

CONFIG = "/api/admin/config"
FEST = "/api/fest"
CAMPUSES = "/api/admin/campuses"
CATEGORIES = "/api/admin/event-categories"
_ids = itertools.count(1)


def make_account(role: str = Role.ADMIN) -> Account:
    n = next(_ids)
    participant = role == Role.PARTICIPANT
    return Account.objects.create_account(
        f"fest{n}@example.com",
        password="correct horse battery staple",
        full_name="Fest Tester",
        role=role,
        participant_type=ParticipantType.NMIMS if participant else ParticipantType.STAFF,
        state=AccountState.ACTIVE,
        unique_user_id=f"TF26-{9000 + n:08d}" if participant else None,
    )


def client_for(account: Account | None = None) -> Client:
    client = Client(enforce_csrf_checks=True)
    if account is not None:
        assert client.post("/probe/sign-in", {"account": account.pk}).status_code == 200
    client.get("/probe/csrf")
    return client


def admin_client() -> Client:
    return client_for(make_account(Role.ADMIN))


def send(client: Client, method: str, url: str, body: dict | None = None):
    headers = {"HTTP_X_CSRFTOKEN": client.cookies[settings.CSRF_COOKIE_NAME].value}
    if method == "GET":
        return client.get(url)
    return client.generic(method, url, json.dumps(body or {}), "application/json", **headers)


def configure(client: Client, changes: dict, *, reason: str = "Festival setup"):
    """PATCH the configuration at the version the client reads now."""
    version = client.get(CONFIG).json()["version"]
    return send(client, "PATCH", CONFIG, {"version": version, "reason": reason, **changes})


def configured(client: Client, changes: dict, *, reason: str = "Festival setup") -> dict:
    response = configure(client, changes, reason=reason)
    assert response.status_code == 200, response.content
    return response.json()


def refused(response, status: int = 400, code: str = "VALIDATION_FAILED") -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    return body


def config_changes():
    """`config.changed` records made by an account (the migration's seed record is SYSTEM's)."""
    return AuditLog.objects.filter(action=AuditAction.CONFIG_CHANGED, actor__isnull=False).order_by("id")
