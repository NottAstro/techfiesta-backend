"""TEST-ONLY helpers for the 4.7b1 announcement tests.

`make_announcement` and `make_dispatch` write rows directly (the services are tested through the API); the
request helpers go through the real middleware with CSRF enforced and a real session (`pytest.mark.urls
("tests.security.probe_urls")`). Test modules import these absolutely: `tests/` has no `__init__.py` files."""

from __future__ import annotations

import itertools
import secrets
import uuid
from datetime import datetime, timedelta

from django.utils import timezone

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit.models import AuditLog
from apps.content import announcements
from apps.content.models import (
    Announcement,
    AnnouncementDispatch,
    AnnouncementSeverity,
    DispatchAudience,
    DispatchState,
)
from apps.events.models import RegisterableEvent
from apps.ledger.keys import ALPHABET
from tests.festival.fest_helpers import admin_client, client_for, make_account, refused, send

__all__ = [
    "ADMIN_URL",
    "DASHBOARD_URL",
    "PREFERENCES_URL",
    "PUBLIC_URL",
    "admin_client",
    "audit_rows",
    "client_for",
    "create",
    "make_account",
    "make_announcement",
    "make_dispatch",
    "make_participant",
    "new_ref",
    "refused",
    "send",
    "url",
]

PUBLIC_URL = "/api/announcements"
DASHBOARD_URL = "/api/dashboard/announcements"
PREFERENCES_URL = "/api/notifications/preferences"
ADMIN_URL = "/api/admin/announcements"
_ids = itertools.count(1)


def url(row_or_ref, suffix: str = "") -> str:
    ref = row_or_ref if isinstance(row_or_ref, str) else row_or_ref["id"]
    return f"{ADMIN_URL}/{ref}{suffix}"


def new_ref() -> str:
    return "AN-" + "".join(ALPHABET[secrets.randbelow(32)] for _ in range(8))


def make_participant(
    *, name: str = "Asha Student", state: str = AccountState.ACTIVE, role: str = Role.PARTICIPANT
):
    n = next(_ids)
    return Account.objects.create_account(
        f"ann{n}-{secrets.token_hex(3)}@example.com",
        password="correct horse battery staple",
        full_name=name,
        role=role,
        participant_type=ParticipantType.EXTERNAL if role == Role.PARTICIPANT else ParticipantType.STAFF,
        state=state,
        unique_user_id=(
            f"TF26-{8000 + n:08d}"
            if role == Role.PARTICIPANT
            and state not in (AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL)
            else None
        ),
    )


def _admin() -> Account:
    found = Account.objects.filter(role=Role.ADMIN).first()
    return found or make_participant(name="Fest Admin", role=Role.ADMIN)


def make_announcement(
    *,
    title: str | None = None,
    body: str = "Moved to **Hall B**.\n\nSecond paragraph.",
    severity: str = AnnouncementSeverity.IMPORTANT,
    event: RegisterableEvent | None = None,
    published_at: datetime | None | str = "now",
    expires_at: datetime | None = None,
    pinned: bool = False,
    email: bool = False,
    unpublished: bool = False,
    admin: Account | None = None,
) -> Announcement:
    """A row as the service would have stored it. `published_at="now"` is one minute ago (LIVE); None is a
    draft."""
    now = timezone.now()
    actor = admin or _admin()
    if published_at == "now":
        published_at = now - timedelta(minutes=1)
    n = next(_ids)
    return Announcement.objects.create(
        ref=new_ref(),
        title=title or f"Announcement {n}",
        body=body,
        severity=severity,
        event=event,
        published_at=published_at,
        expires_at=expires_at,
        is_pinned=pinned,
        email_dispatch=email,
        email_acknowledged_at=now if email else None,
        unpublished_at=now if unpublished else None,
        unpublished_by=actor if unpublished else None,
        unpublish_reason="Withdrawn" if unpublished else None,
        created_by=actor,
        updated_by=actor,
        version=1,
    )


def make_dispatch(
    announcement: Announcement,
    *,
    state: str = DispatchState.QUEUED,
    rate: int = 60,
    started_at: datetime | None = None,
) -> AnnouncementDispatch:
    now = timezone.now()
    return AnnouncementDispatch.objects.create(
        announcement=announcement,
        correlation_id=uuid.uuid4(),
        title=announcement.title,
        body=announcement.body,
        severity=announcement.severity,
        audience=DispatchAudience.ALL_PARTICIPANTS,
        rate_per_minute=rate,
        state=state,
        queued_count=0,
        suppressed_count=0,
        started_at=started_at or now,
        fanned_out_at=now if state == DispatchState.QUEUED else None,
        cancelled_at=now if state == DispatchState.CANCELLED else None,
    )


def create(client, **fields):
    """POST a minimal valid announcement; returns the response."""
    body = {"title": f"Notice {next(_ids)}", "body": "Hello **all**.", "severity": "INFO", **fields}
    return send(client, "POST", ADMIN_URL, body)


def audit_rows(action: str, target_id: str | None = None):
    rows = AuditLog.objects.filter(action=action).order_by("id")
    if target_id is not None:
        rows = rows.filter(target_id=target_id)
    return rows


# `announcements` is imported so a test module can reach the notice constants through one import.
NOTICES = announcements
