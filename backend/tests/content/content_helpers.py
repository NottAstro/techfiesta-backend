"""TEST-ONLY helpers for the 4.2a content tests.

Requests go through the real middleware with CSRF enforced and a real session (`tests.security.probe_urls`
supplies the sign-in probe; use `pytest.mark.urls("tests.security.probe_urls")` in the module). Test modules
import these absolutely (`from tests.content.content_helpers import ...`): `tests/` has no `__init__.py`
files."""

from __future__ import annotations

import itertools
import json
from datetime import timedelta

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.test.client import encode_multipart
from django.utils import timezone

from apps.accounts.models import AccountSession
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.content.test_content_images_fixtures import png_plain
from tests.festival.fest_helpers import admin_client, client_for, make_account, refused, send

__all__ = [
    "FAQ",
    "SPEAKERS",
    "SPONSORS",
    "TIERS",
    "admin_client",
    "audit_rows",
    "client_for",
    "idle",
    "make_account",
    "new_faq",
    "new_speaker",
    "new_sponsor",
    "new_tier",
    "patch",
    "public_get",
    "refused",
    "send",
    "upload",
]

TIERS = "/api/admin/sponsor-tiers"
SPONSORS = "/api/admin/sponsors"
SPEAKERS = "/api/admin/speakers"
FAQ = "/api/admin/faq"
_ids = itertools.count(1)


def _created(response, key: str) -> dict:
    assert response.status_code == 201, response.content
    return response.json()[key]


def new_tier(client, **fields) -> dict:
    n = next(_ids)
    return _created(send(client, "POST", TIERS, {"name": f"Tier {n}", **fields}), "tier")


def new_sponsor(client, tier: dict | None = None, **fields) -> dict:
    n = next(_ids)
    tier = tier or new_tier(client)
    body = {"name": f"Sponsor {n}", "tier_id": tier["id"], **fields}
    return _created(send(client, "POST", SPONSORS, body), "sponsor")


def new_speaker(client, **fields) -> dict:
    n = next(_ids)
    body = {"kind": "SPEAKER", "name": f"Speaker {n}", **fields}
    return _created(send(client, "POST", SPEAKERS, body), "speaker")


def new_faq(client, **fields) -> dict:
    n = next(_ids)
    body = {"question": f"Question {n}?", "answer": f"Answer {n}.", "keywords": [f"keyword{n}"], **fields}
    return _created(send(client, "POST", FAQ, body), "entry")


def patch(client, url: str, row: dict, **fields):
    """PATCH at the version the body shows."""
    return send(client, "PATCH", url, {"version": row["version"], **fields})


def upload(
    client,
    url: str,
    row: dict,
    content: bytes | None = None,
    *,
    field: str = "logo",
    filename: str = "upload.png",
    version=None,
    reason: str | None = None,
    extra: dict | None = None,
    **meta,
):
    """PUT a multipart upload at the version the body shows (CSRF header included). `meta` overrides WSGI
    keys, for example `CONTENT_LENGTH=""`."""
    data = {
        field: SimpleUploadedFile(filename, png_plain() if content is None else content, "image/png"),
        "version": str(row["version"] if version is None else version),
    }
    if reason is not None:
        data["reason"] = reason
    data.update(extra or {})
    boundary = "BoUnDaRy"
    headers = {"HTTP_X_CSRFTOKEN": client.cookies[settings.CSRF_COOKIE_NAME].value}
    return client.generic(
        "PUT",
        url,
        encode_multipart(boundary, data),
        content_type=f"multipart/form-data; boundary={boundary}",
        **headers,
        **meta,
    )


def public_get(path: str, client: Client | None = None, **headers):
    return (client or Client()).get(path, **headers)


def audit_rows(action: AuditAction | str, target_id: int | None = None):
    rows = AuditLog.objects.filter(action=action).order_by("id")
    if target_id is not None:
        rows = rows.filter(target_id=str(target_id))
    return rows


def idle(minutes: int = 45) -> None:
    """Make every stored session idle for `minutes` while its recorded expiry stays in the future, so the next
    request that carries it ends it destructively (the idle branch of the inactivity middleware)."""
    delta = timedelta(minutes=minutes)
    for row in AccountSession.objects.all():
        AccountSession.objects.filter(pk=row.pk).update(last_activity_at=timezone.now() - delta)


def json_of(response) -> dict:
    return json.loads(response.content)
