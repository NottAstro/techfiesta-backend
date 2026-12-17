"""The Event Coordinator's export (FR-ANL-23, AT-ANL-07; 4.14 plan C-2; ED-35, ED-C16).

Two steps, and the assignment is judged at both, under a `FOR SHARE` lock that an unassignment waits behind:

1. `prepare` checks the assignment and the row cap, audits, and returns a short-lived signed token that names
   the account and the event. No file and no copy of the data is kept.
2. `download` checks the assignment again, checks the token against the caller and the event, spends it (one
   token, one download), reads the rows, audits, and only then renders the CSV.

The spent token is marked in the cache for the rest of its life. Without the cache the download is refused
(503), never allowed. A download that fails after that point also spends the token: prepare again.

Columns are the least that serves attendance: never an email, a mobile number, a SAP ID or any welfare or
accommodation value. The CSV writer is the exports' own (formula-injection safe)."""

from __future__ import annotations

import logging
import re
import secrets

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.accounts.throttles import RateLimitStoreUnavailable
from apps.attendance.models import AttendanceRecord
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.timeouts import local_timeouts
from apps.core.errors import ApiError, ErrorCode
from apps.events import scope
from apps.events.models import REF_PATTERN, RegisterableEvent
from apps.registrations.models import Registration

from ..errors import invalid, not_found
from . import csvfile
from .service import TOO_MANY, Export

COLUMNS = ("Unique User ID", "Name", "Registration state", "Checked in")
COLUMNS_VERSION = 1
TOKEN_SECONDS = 600
MAX_TOKEN_LENGTH = 512
SALT = "apps.reconciliation.event-roster"
SPENT_KEY = "event-roster-spent:"
BAD_TOKEN = "Prepare the export again."  # noqa: S105  (a message, not a credential)

logger = logging.getLogger(__name__)


def _require_assignment(actor_id: int, event_ref: str) -> tuple[Account, RegisterableEvent]:
    """Inside a transaction: the Coordinator as stored now, and the event they are assigned to now."""
    if re.fullmatch(REF_PATTERN, event_ref) is None:  # before any query: a NUL byte must not reach one
        raise not_found("There is no such event.")
    actor = scope.lock_actor(actor_id, roles={Role.EVENT_COORDINATOR})
    event = RegisterableEvent.objects.filter(ref=event_ref).first()
    if event is None:
        raise not_found("There is no such event.")
    if not scope.is_assigned_under_share_lock(actor.pk, event.pk):
        raise ApiError(ErrorCode.FORBIDDEN, scope.OWN_EVENTS_ONLY, status=403)
    return actor, event


def _within_cap(count: int) -> int:
    if count > settings.RECONCILIATION_EXPORT_MAX_ROWS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            TOO_MANY,
            status=400,
            errors={"filters": TOO_MANY},
            extra={"detail_code": "TOO_MANY_ROWS"},
        )
    return count


def _audit(action: AuditAction, actor: Account, event: RegisterableEvent, rows: int, source_address) -> None:
    audit.record(
        action,
        actor=actor,
        correlation_id=audit.new_correlation_id(),
        source_address=source_address,
        target=("event_roster", event.ref),
        event_ref=event.ref,
        metadata={"row_count": rows, "columns_version": COLUMNS_VERSION},
    )


def prepare(event_ref: str, *, actor_id: int, source_address: str | None) -> dict:
    with transaction.atomic():
        actor, event = _require_assignment(actor_id, event_ref)
        count = _within_cap(Registration.objects.filter(event_id=event.pk).count())
        _audit(AuditAction.EVENT_ROSTER_EXPORT_CREATED, actor, event, count, source_address)
    token = signing.dumps({"a": actor.pk, "e": event.pk, "n": secrets.token_urlsafe(12)}, salt=SALT)
    return {"token": token, "expires_in": TOKEN_SECONDS, "row_count": count}


def _claims(token: object) -> dict:
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_LENGTH:
        raise invalid("token", BAD_TOKEN)
    try:
        return signing.loads(token, salt=SALT, max_age=TOKEN_SECONDS)
    except signing.BadSignature:  # includes an expired signature
        raise invalid("token", BAD_TOKEN) from None


def _spend(nonce: str) -> None:
    """Mark the token used; `add` is atomic, so of two downloads at once only one passes. Fails closed."""
    try:
        first = cache.add(SPENT_KEY + nonce, 1, timeout=TOKEN_SECONDS)
    except Exception as exc:  # any store failure, whatever the backend raises
        logger.error("Export token store unavailable: %s", type(exc).__name__)
        raise RateLimitStoreUnavailable from exc
    if not first:
        raise invalid("token", BAD_TOKEN)


def download(event_ref: str, token: object, *, actor_id: int, source_address: str | None) -> Export:
    with transaction.atomic():
        actor, event = _require_assignment(actor_id, event_ref)  # before the token: scope is judged first
        claims = _claims(token)
        nonce = claims.pop("n", None)
        if not nonce or claims != {"a": actor.pk, "e": event.pk}:
            raise invalid("token", BAD_TOKEN)
        _spend(nonce)  # only after the token is known to be the caller's own, for this event
        checked_in = AttendanceRecord.objects.filter(registration_id=OuterRef("pk"))
        with local_timeouts(statement=120):
            rows = list(
                Registration.objects.filter(event_id=event.pk)
                .annotate(checked_in=Exists(checked_in))
                .order_by("id")
                .values_list("participant__unique_user_id", "participant__full_name", "state", "checked_in")[
                    : settings.RECONCILIATION_EXPORT_MAX_ROWS + 1
                ]
            )
        _within_cap(len(rows))
        _audit(AuditAction.EVENT_ROSTER_EXPORTED, actor, event, len(rows), source_address)
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    return Export(f"tf-event-{event.ref}-{stamp}.csv", csvfile.render(COLUMNS, rows), len(rows))
