"""Staff reads of registrations (slice 4.6a2; plan section 22; ED-35, ED-C16; FR-RBAC-6).

Read only, no audit. The capability (`VIEW_EVENTS`: Admin and Event Coordinator, no other role) is checked by
the view before anything here runs; scope is judged here, on the account as stored now, through the events
scope helpers. An Admin sees every event; a Coordinator only its effectively assigned events: a foreign
event is 403 (as AT-RBAC-02), and a foreign registration reference is 404, exactly as an unknown one, so
a reference cannot be probed. The participant is shown by name and Unique User ID only (NFR-PRIV-1): no
email, mobile, SAP ID, gender, welfare or any other profile field is read.
"""

from __future__ import annotations

import unicodedata

from django.db.models import Q, QuerySet

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.core.errors import ApiError, ErrorCode
from apps.events import scope, validation
from apps.events.models import RegisterableEvent

from .models import Registration
from .types import RegistrationState

NOT_FOUND = "There is no such record."
MAX_SEARCH = 100
STATES = frozenset(s.value for s in RegistrationState)


def event_for(actor: Account, event_id: int) -> RegisterableEvent:
    """The event, if `actor` may see it: 404 unknown, 403 for a Coordinator not assigned to it."""
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise validation.not_found("There is no such event.")
    scope.require_view(actor, event)
    return event


def parse_state(raw: str | None) -> str | None:
    if raw is None or raw == "":
        return None
    if raw not in STATES:
        raise validation.field_error("state", "Must be a registration state.")
    return raw


def parse_search(raw: str | None) -> str:
    """The `q` filter: trimmed, at most 100 characters, no control character (a NUL would be a 500)."""
    value = (raw or "").strip()
    if len(value) > MAX_SEARCH:
        raise validation.field_error("q", f"At most {MAX_SEARCH} characters.")
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise validation.field_error("q", "Must not contain control characters.")
    return value


def registrations_of_event(event: RegisterableEvent, *, state: str | None, term: str) -> QuerySet:
    rows = Registration.objects.filter(event_id=event.pk)
    if state is not None:
        rows = rows.filter(state=state)
    if term:
        rows = rows.filter(
            Q(participant__full_name__icontains=term) | Q(participant__unique_user_id__icontains=term)
        )
    # Only the two participant columns shown are read (minimisation).
    return (
        rows.select_related("order", "option", "participant")
        .only(
            "ref",
            "state",
            "is_paid",
            "void_reason",
            "created_at",
            "order__ref",
            "option__title",
            "participant__full_name",
            "participant__unique_user_id",
        )
        .order_by("-created_at", "-id")
    )


def registration_for(actor: Account, ref: str) -> Registration:
    """One registration by reference, looked up once with the actor's scope inside the query: a Coordinator's
    foreign reference and an unknown one take the same path and answer the same 404."""
    stored = current_actor(actor.pk, roles=scope.STAFF_ROLES)
    rows = Registration.objects.filter(ref=ref)
    if stored.role != Role.ADMIN:
        rows = rows.filter(event_id__in=scope.assigned_event_ids(stored.pk))
    registration = rows.select_related("event", "order", "option", "participant").first()
    if registration is None:
        raise ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)
    return registration
