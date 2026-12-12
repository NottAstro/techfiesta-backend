"""The one place that decides which grants count (Task 11, C-3; FR-RBAC-16, FR-DATA-28).

Read on every request and never cached, so a revocation, an expiry, a suspension, a role change or a security
state applies to the very next request. Two selectors (4.3 E-29, H H-2): `listed_grants` LISTS (`/me`, the
grants view) and never authorises; `has_permission` DECIDES and requires a `context` (`NO_CONTEXT`, or an
`EventContext` that only `events.scope.grant_context` builds). A grant counts only if all of these hold, in
one statement:
- it is not revoked;
- `expires_at` is null or after the current time (a grant is refused exactly at `expires_at`; FR-RBAC-9);
- the holder's current role may hold the permission (FR-RBAC-8, C-2);
- the holder is `ACTIVE`;
- a Volunteer holder has security state `NONE` (OD-31: "approved Volunteer");
- (a decision only) its scope is the decision's context, and a scoped event is not archived.
`apps.access` does not import `apps.events` at module level: the scope event is a plain foreign key here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.db.models import Case, IntegerField, Q, QuerySet, Value, When
from django.utils import timezone

from apps.accounts.models import Account

from .capabilities import HOLDER_ROLES, Capability, grantable_by, in_authority, role_has
from .eligibility import holder_q
from .models import PermissionGrant

STATUS_ACTIVE = "ACTIVE"
STATUS_EXPIRED = "EXPIRED"
STATUS_REVOKED = "REVOKED"


def live_q(now: datetime) -> Q:
    """Not revoked and not expired at `now`: the state of the grant row alone."""
    return Q(revoked_at__isnull=True) & (Q(expires_at__isnull=True) | Q(expires_at__gt=now))


def _holder_may_hold() -> Q:
    """The holder is eligible for the grant's permission (joined on the account row): the one rule of
    `eligibility.holder_q` (role may hold it, ACTIVE, an approved Volunteer)."""
    allowed = Q(pk__in=[])
    for permission in HOLDER_ROLES:
        allowed |= Q(permission=permission) & holder_q(permission, "account__")
    return allowed


@dataclass(frozen=True)
class EventContext:
    """The event a decision is made for (FR-RBAC-3c, E-29). Built only by `events.scope.grant_context(event)`,
    from an event row the calling service has read under its own lock; `event_id` and `archived` come from
    that row. Never build one from a request field (URL, body or query)."""

    event_id: int
    archived: bool


@dataclass(frozen=True)
class LabSessionContext:
    """The lab session a decision is made for (4.8a, SQB-15, E-29). Built only by
    `sidequest.scope.grant_context(session)`, from a session row the calling service has read under its own
    lock. `session_open` means the session is open, or was closed less than `result_upload_window_minutes`
    ago (SQB-18). Never build one from a request field."""

    session_id: int
    event_id: int
    event_archived: bool
    session_open: bool


class _NoContext:
    """The decision has no event: only unscoped grants count."""

    def __repr__(self) -> str:
        return "NO_CONTEXT"


NO_CONTEXT = _NoContext()


def _scope_not_archived_q() -> Q:
    """Unscoped, or scoped to an event that is not archived (a grant on an archived event confers nothing)."""
    return Q(scope_event__isnull=True) | Q(scope_event__archived_at__isnull=True)


def listed_grants(account: Account, *, now: datetime | None = None) -> QuerySet[PermissionGrant]:
    """LISTING ONLY, never to authorise (E-29): the live, holder-eligible grants of `account` at `now` (the
    C-3 rule), of any scope, each with its scope event loaded. Judged against the account row as stored, not
    against the instance passed. A grant scoped to an archived event is still here (the grants view shows it
    with its status); `/me` and `effective_grant_ids` leave it out, since it confers nothing."""
    now = now or timezone.now()
    return (
        PermissionGrant.objects.filter(account_id=account.pk)
        .filter(live_q(now), _holder_may_hold())
        .select_related("scope_event", "scope_lab_session")
        .order_by("permission", "pk")
    )


def effective_grants(account: Account, *, now: datetime | None = None) -> QuerySet[PermissionGrant]:
    """A listing function (the Phase 2 name, kept): `listed_grants`. It does not decide anything."""
    return listed_grants(account, now=now)


def effective_grant_ids(account: Account, *, now: datetime) -> set[int]:
    """The ids of the listed grants that count at all: `listed_grants` less those scoped to an archived event
    (the grants view's "counting" set, M-1). A listing, not a decision."""
    counting = listed_grants(account, now=now).filter(_scope_not_archived_q())
    return set(counting.values_list("pk", flat=True))


def has_permission(
    account: Account, permission: str, *, context: EventContext | LabSessionContext | _NoContext, now=None
) -> bool:
    """Whether `account` holds `permission` for `context` (E-29, H H-2). `context` is required and has no
    default, so a caller cannot forget it. `NO_CONTEXT`: only grants with no scope count. An `EventContext`:
    those, plus grants scoped to that event while the event is not archived. A `LabSessionContext` (4.8a): the
    same two, plus grants scoped to that lab session while `session_open`."""
    unscoped = Q(scope_event__isnull=True, scope_lab_session__isnull=True)
    if context is NO_CONTEXT:
        counts = unscoped
    elif isinstance(context, EventContext):
        counts = unscoped
        if not context.archived:
            counts |= Q(scope_event_id=context.event_id, scope_event__archived_at__isnull=True)
    elif isinstance(context, LabSessionContext):
        counts = unscoped
        if not context.event_archived:
            counts |= Q(scope_event_id=context.event_id, scope_event__archived_at__isnull=True)
        if context.session_open:
            counts |= Q(scope_lab_session_id=context.session_id)
    else:
        raise TypeError(
            "context must be NO_CONTEXT, an EventContext (events.scope.grant_context) or a LabSessionContext "
            "(sidequest.scope.grant_context)."
        )
    return listed_grants(account, now=now).filter(counts, permission=permission).exists()


def scope_payload(grant: PermissionGrant) -> dict | None:
    """The `scope` of a grant as the API shows it (plan 6.4): null, or the event it is limited to."""
    if grant.scope_lab_session_id is not None:
        session = grant.scope_lab_session
        return {
            "type": "LAB_SESSION",
            "session_id": session.pk,
            "session_ref": session.ref,
            "label": session.label,
        }
    if grant.scope_event_id is None:
        return None
    event = grant.scope_event
    return {"type": "EVENT", "event_id": event.pk, "event_ref": event.ref, "title": event.title}


def permission_entries(account: Account, *, now: datetime | None = None) -> list[dict]:
    """`GET /api/auth/me` shape: `[{"permission", "expires_at", "scope"}]`, one entry per grant that counts. A
    listing: `scope` is for display (a grant on an archived event is omitted, it confers nothing)."""
    return [
        {
            "permission": g.permission,
            "expires_at": g.expires_at.isoformat() if g.expires_at else None,
            "scope": scope_payload(g),
        }
        for g in listed_grants(account, now=now).filter(_scope_not_archived_q())
    ]


def grant_status(grant: PermissionGrant, now: datetime) -> str:
    if grant.revoked_at is not None:
        return STATUS_REVOKED
    if grant.expires_at is not None and grant.expires_at <= now:
        return STATUS_EXPIRED
    return STATUS_ACTIVE


def grants_of(
    account_id: int,
    *,
    permissions: frozenset[str] | None,
    now: datetime,
    own_event_ids: QuerySet | None = None,
) -> QuerySet:
    """Every grant of an account (any status), live first, then newest first (AT-RBAC-20). `permissions`
    narrows the list to those permissions (a non-Admin sees `PROCTOR` only); `None` means all.
    `own_event_ids` (C-6, plan 3.9): for an Event Coordinator viewer, the ids of the events they are assigned
    to; the list then holds unscoped grants and grants scoped to those events only. `None` means no limit."""
    grants = PermissionGrant.objects.filter(account_id=account_id).select_related(
        "scope_event", "scope_lab_session"
    )
    if permissions is not None:
        grants = grants.filter(permission__in=permissions)
    if own_event_ids is not None:
        grants = grants.filter(Q(scope_event__isnull=True) | Q(scope_event_id__in=own_event_ids))
    return grants.order_by(
        Case(When(live_q(now), then=Value(0)), default=Value(1), output_field=IntegerField()),
        "-granted_at",
        "-pk",
    )


OUT_OF_AUTHORITY = object()  # `visible_permissions`: the target is outside the viewer's authority


def visible_permissions(viewer: Account, target: Account):
    """Which permissions of `target` the viewer may list (C-6): `None` for every grant (GRANT_ANY, an Admin);
    otherwise the permissions the viewer may grant, provided the target is within the viewer's authority, else
    `OUT_OF_AUTHORITY`."""
    if role_has(viewer.role, Capability.GRANT_ANY):
        return None
    if not in_authority(viewer.role, target.role):
        return OUT_OF_AUTHORITY
    return grantable_by(viewer.role)
