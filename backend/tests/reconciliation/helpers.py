# ruff: noqa: E501, S608  (fixed SQL text in tests)
"""TEST-ONLY helpers for the 4.14b1 tests (absolute imports: `from tests.reconciliation.helpers import ...`)."""

from __future__ import annotations

import itertools
import json
import uuid

from django.conf import settings
from django.db import connection
from django.test import Client

from apps.accounts.models import Account, Role
from apps.reconciliation import checks
from apps.reconciliation.checks import CheckResult
from apps.reconciliation.types import CheckStatus
from tests.festival.fest_helpers import client_for, make_account

BASE = "/api/admin/reconciliation"
_keys = itertools.count(1)
REASON = "Checked against the gateway statement"


def admin() -> Account:
    return make_account(Role.ADMIN)


def new_key() -> str:
    return f"rk-{next(_keys):06d}-{uuid.uuid4().hex[:8]}"


def signed_in(account: Account) -> Client:
    return client_for(account)


def get(client: Client, url: str):
    return client.get(url)


def post(client: Client, url: str, body: dict | None = None, *, key: str | None = "auto", **extra):
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    headers = {"HTTP_X_CSRFTOKEN": token, **extra}
    if key == "auto":
        headers["HTTP_IDEMPOTENCY_KEY"] = new_key()
    elif key:
        headers["HTTP_IDEMPOTENCY_KEY"] = key
    return client.generic(
        "POST", url, json.dumps(body if body is not None else {}), "application/json", **headers
    )


def passing(ident: str = "T-0"):
    """A registry of one check that passes (for the close-out flow tests, which prove the engine, not the
    sources: each check has its own tests)."""
    return ((ident, "A test check", lambda: CheckResult("", "", CheckStatus.PASS), False, "b1"),)


def only_checks(monkeypatch, registry) -> None:
    monkeypatch.setattr(checks, "REGISTRY", registry)


def scalar(sql: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
        return row[0] if row else None


def insert_event(*, seq: int, kind: str, actor_id: int, report: bool | None = None) -> int:
    """A raw event insert (the guard triggers still apply); returns its id."""
    has_report = (kind == "CLOSED") if report is None else report
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO reconciliation_closeoutevent (seq, kind, actor_id, reason, report, report_sha256, "
            "correlation_id) VALUES (%s, %s, %s, 'a reason for the test', %s, %s, %s) RETURNING id",
            [
                seq,
                kind,
                actor_id,
                json.dumps({"counts": {}}) if has_report else None,
                "a" * 64 if has_report else None,
                str(uuid.uuid4()),
            ],
        )
        return cursor.fetchone()[0]
