# ruff: noqa: E501
# ruff: noqa: S101
"""TEST-ONLY helpers for the 4.8b result-import tests: start attempts through the real desk routes, build a
result file for them, and upload it through the real multipart route."""

from __future__ import annotations

import itertools
import uuid

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.accounts.models import Account
from apps.sidequest.models import Attempt, SideQuestSettings
from tests.accounts.auth_api import Api
from tests.sidequest import xlsx_build as xb
from tests.sidequest.world import LAB, World, call, do_checkin, do_start, key, signed_in

RESULTS = f"{LAB}/results"
_handles = itertools.count(1)


def new_handle() -> str:
    return f"typist{next(_handles):04d}"


def attempt_for(world: World, who: Account, *, handle: str | None = None, terminal: str = "LAB-A-01",
                tier: str = "EASY", finish: bool = False, operator: Account | None = None, session=None) -> Attempt:  # fmt: skip
    """Check `who` in and start an attempt (the real routes, signed in as `operator` or an Admin)."""
    api = signed_in(operator or world.admin)
    handle = handle or new_handle()
    checkin = do_checkin(api, world, who, session=session)
    assert checkin.status_code in (200, 201), checkin.content
    started = do_start(
        api, checkin.json()["checkin"]["ref"], terminal=terminal, tier=tier, external_handle=handle
    )
    assert started.status_code == 201, started.content
    ref = started.json()["attempt"]["ref"]
    if finish:
        done = call(api, "POST", f"{LAB}/attempts/{ref}/finish", {})
        assert done.status_code == 200, done.content
    return Attempt.objects.get(ref=ref)


def allow_attempts(n: int) -> None:
    SideQuestSettings.objects.filter(pk=1).update(default_daily_limit=n)


def row_for(world: World, attempt: Attempt, who: Account, **kw) -> list[object]:
    """One result row naming `attempt`, correct in every field unless overridden."""
    values = {
        "handle": attempt.external_handle,
        "uid": who.unique_user_id,
        "event": world.event.ref,
        "day": attempt.festival_day,
        "number": attempt.attempt_number_for_day,
        "tier": attempt.tier.code,
        "terminal": attempt.terminal_assigned.code,
    }
    values.update(kw)
    handle, uid = values.pop("handle"), values.pop("uid")
    return xb.result_row(handle, uid, **values)


def csrf(api: Api) -> str:
    return api.client.cookies[settings.CSRF_COOKIE_NAME].value


def upload(api: Api, session_ref: str, data: bytes, *, idem: str | None = None, name: str = "results.xlsx",
           extra_fields: dict | None = None, **headers):  # fmt: skip
    body = {"session": session_ref, "file": SimpleUploadedFile(name, data), **(extra_fields or {})}
    extra = {"HTTP_X_CSRFTOKEN": csrf(api), "HTTP_IDEMPOTENCY_KEY": idem or key()}
    extra.update({f"HTTP_{k.upper().replace('-', '_')}": v for k, v in headers.items()})
    return api.client.post(f"{RESULTS}/import", body, **extra)


def uid_of(who: Account) -> str:
    return who.unique_user_id


def fresh_key() -> str:
    return f"imp-{uuid.uuid4().hex[:16]}"
