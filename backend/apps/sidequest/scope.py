"""Who may do what at the lab, decided on the account row as stored now and the session row read under lock
(plan A.3; E-29, SQB-1, SQB-18). A capability only admits a role; this module decides the named permission and
the scope.

- **Configure** (`CONFIGURE_SIDEQUEST`): Admin and SideQuest Manager directly; an Event Coordinator only while
  holding a live, unscoped `SIDEQUEST_MANAGE` (FR-RBAC-3b). `SIDEQUEST_REVIEW` confers nothing here.
- **Operate the lab** (`OPERATE_LAB`): Admin and SideQuest Manager directly; an Event Coordinator or a
  Volunteer only while holding a live `PROCTOR` that counts for the session's context (SQB-1, ED-C16).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from apps.access import selectors
from apps.access.selectors import NO_CONTEXT, LabSessionContext
from apps.accounts.models import Account, Role
from apps.events.models import RegisterableEvent

from . import clock
from .errors import forbidden
from .models import Attempt, LabSession, SideQuestSettings

DIRECT_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER})
OPERATOR_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER})
FLAG_ROLES = OPERATOR_ROLES
VIEW_ATTEMPT_ROLES = OPERATOR_ROLES
REVIEW_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR})
EVIDENCE_VIEW_ROLES = REVIEW_ROLES
FORCE_SETTLE_ROLES = frozenset({Role.ADMIN})
REVERSAL_FILE_ROLES = frozenset({Role.ADMIN, Role.COIN_MANAGER})
CONFIGURE_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR})
LIMIT_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER})
NOT_CONFIGURER = "You may not configure SideQuest."
NOT_OPERATOR = "You may not operate the lab for this session."
NOT_UPLOADER = "You may not upload results for this session."
NOT_VIEWER = "You may not see these result files."
NOT_FLAGGER = "You may not flag this attempt."
NOT_REVIEWER = "You may not review SideQuest attempts."
NOT_ATTEMPT_VIEWER = "You may not view this attempt."
NOT_EVIDENCE_VIEWER = "You may not view SideQuest evidence."


def session_in_working_period(session: LabSession, *, window_minutes: int, now: datetime) -> bool:
    """The session is open, or was closed less than `result_upload_window_minutes` ago (SQB-18)."""
    if session.closed_at is None:
        return True
    return now < session.closed_at + timedelta(minutes=window_minutes)


def grant_context(
    session: LabSession,
    *,
    event: RegisterableEvent | None = None,
    window_minutes: int | None = None,
    now: datetime | None = None,
) -> LabSessionContext:
    """The only constructor of the `LabSessionContext` that `access.selectors.has_permission` takes (E-29).
    `session` must be a row the calling service has read under its own lock."""
    now = now or clock.instant()
    if event is None:
        event = RegisterableEvent.objects.get(pk=session.activity.event_id)
    if window_minutes is None:
        window_minutes = SideQuestSettings.objects.get(pk=1).result_upload_window_minutes
    return LabSessionContext(
        session_id=session.pk,
        event_id=event.pk,
        event_archived=event.archived_at is not None,
        session_open=session_in_working_period(session, window_minutes=window_minutes, now=now),
    )


def session_claim(session_id: int) -> LabSessionContext:
    """A CLAIM of a session id for `lookup.find(context=...)`: it carries no authority. The desk reads the
    session
    row under lock and rebuilds the real context from it (E-29); nothing is judged from this one."""
    return LabSessionContext(session_id=session_id, event_id=0, event_archived=False, session_open=False)


def require_operator(
    actor: Account,
    session: LabSession,
    *,
    event: RegisterableEvent | None = None,
    now: datetime | None = None,
    window_minutes: int | None = None,
) -> LabSessionContext:
    """403 unless `actor` (as stored now) may operate the lab for `session`. Returns the context used."""
    context = grant_context(session, event=event, window_minutes=window_minutes, now=now)
    if actor.role in DIRECT_ROLES:
        return context
    if actor.role in OPERATOR_ROLES and selectors.has_permission(actor, "PROCTOR", context=context, now=now):
        return context
    raise forbidden(NOT_OPERATOR)


def require_configurer(actor: Account, *, now: datetime | None = None) -> None:
    """403 unless `actor` may configure SideQuest (FR-RBAC-3b, AT-RBAC-03)."""
    if actor.role in DIRECT_ROLES:
        return
    if actor.role == Role.EVENT_COORDINATOR and selectors.has_permission(
        actor, "SIDEQUEST_MANAGE", context=NO_CONTEXT, now=now
    ):
        return
    raise forbidden(NOT_CONFIGURER)


def require_limit_proposer(actor: Account) -> None:
    """A SideQuest Manager or an Admin proposes limits and overrides; an Event Coordinator's
    `SIDEQUEST_MANAGE` does not cover them (§2.4 row, SQB-5)."""
    if actor.role not in LIMIT_ROLES:
        raise forbidden("Only a SideQuest Manager or an Admin may propose attempt limits.")


def may_possibly_upload(actor: Account, *, now: datetime | None = None) -> bool:
    """A cheap, non-authoritative test made BEFORE the request body is read (AT-SQ-14): an account that holds
    no `PROCTOR` grant at all, and no assignment that could count, is refused 403 without its file being
    parsed. The authoritative decision is `require_uploader`, made under locks on the session row."""
    if actor.role in DIRECT_ROLES:
        return True
    if actor.role not in (Role.EVENT_COORDINATOR, Role.VOLUNTEER):
        return False
    if selectors.listed_grants(actor, now=now).filter(permission="PROCTOR").exists():
        return True
    if actor.role == Role.EVENT_COORDINATOR:
        from apps.events.scope import assigned_event_ids

        return assigned_event_ids(actor.pk).exists()
    return False


def require_uploader(
    actor: Account,
    session: LabSession,
    *,
    event: RegisterableEvent,
    assigned: bool,
    now: datetime,
    window_minutes: int,
) -> LabSessionContext:
    """403 unless `actor` (as stored now) may upload a result file for `session` (FR-SQ-28, 29; plan B.3). An
    Admin and a SideQuest Manager always. A Volunteer or an Event Coordinator only while a live `PROCTOR`
    counts for the session: a session-scoped one only while the session is open or within
    `result_upload_window_minutes` of its close (SQB-18); an unscoped or event-scoped one always. An Event
    Coordinator also with an effective assignment to the activity's event, which the caller read under its
    shared lock (`assigned`). Never a participant."""
    context = grant_context(session, event=event, window_minutes=window_minutes, now=now)
    if actor.role in DIRECT_ROLES:
        return context
    if actor.role in (Role.EVENT_COORDINATOR, Role.VOLUNTEER) and selectors.has_permission(
        actor, "PROCTOR", context=context, now=now
    ):
        return context
    if actor.role == Role.EVENT_COORDINATOR and assigned:
        return context
    raise forbidden(NOT_UPLOADER)


def may_view_results(actor: Account, event: RegisterableEvent, *, now: datetime | None = None) -> bool:
    """VIEW_RESULT_FILES (plan B.3): an Admin and a SideQuest Manager; an Event Coordinator holding a live
    `SIDEQUEST_REVIEW` that counts for the event, or an effective assignment to it. Nobody else."""
    if actor.role in DIRECT_ROLES:
        return True
    if actor.role != Role.EVENT_COORDINATOR:
        return False
    from apps.events.scope import grant_context as event_context
    from apps.events.scope import is_assigned

    if selectors.has_permission(actor, "SIDEQUEST_REVIEW", context=event_context(event), now=now):
        return True
    return is_assigned(actor.pk, event.pk)


def attempt_proctor_context(
    attempt: Attempt,
    *,
    session: LabSession | None,
    event: RegisterableEvent,
    window_minutes: int,
    now: datetime,
) -> LabSessionContext:
    """E-29 helper for `Attempt`: uses the locked session when present, else event-only context."""
    if session is not None:
        return grant_context(session, event=event, window_minutes=window_minutes, now=now)
    return LabSessionContext(
        session_id=0,
        event_id=event.pk,
        event_archived=event.archived_at is not None,
        session_open=False,
    )


def may_possibly_flag(actor: Account, *, now: datetime | None = None) -> bool:
    """Cheap non-authoritative pre-check BEFORE reading multipart evidence bodies."""
    if actor.role in DIRECT_ROLES:
        return True
    if actor.role not in (Role.EVENT_COORDINATOR, Role.VOLUNTEER):
        return False
    grants = selectors.listed_grants(actor, now=now)
    if grants.filter(permission="PROCTOR").exists():
        return True
    if actor.role == Role.EVENT_COORDINATOR:
        if grants.filter(permission="SIDEQUEST_REVIEW").exists():
            return True
        from apps.events.scope import assigned_event_ids

        return assigned_event_ids(actor.pk).exists()
    return False


def require_flagger(
    actor: Account,
    *,
    attempt: Attempt,
    session: LabSession | None,
    event: RegisterableEvent,
    assigned: bool,
    window_minutes: int,
    now: datetime,
) -> str:
    """SQB-20 / §C.3 `FLAG_ATTEMPT`: direct for Admin/SQM; EC needs PROCTOR for session, live SIDEQUEST_REVIEW
    for event, or effective assignment; Volunteer needs PROCTOR for session ONLY. Never role alone."""
    if actor.role in DIRECT_ROLES:
        return "DIRECT"
    if actor.role in (Role.EVENT_COORDINATOR, Role.VOLUNTEER):
        ctx = attempt_proctor_context(
            attempt, session=session, event=event, window_minutes=window_minutes, now=now
        )
        if selectors.has_permission(actor, "PROCTOR", context=ctx, now=now):
            return "PROCTOR"
    if actor.role == Role.EVENT_COORDINATOR:
        from apps.events.scope import grant_context as event_context

        if selectors.has_permission(actor, "SIDEQUEST_REVIEW", context=event_context(event), now=now):
            return "SIDEQUEST_REVIEW"
        if assigned:
            return "ASSIGNED"
    raise forbidden(NOT_FLAGGER)


def has_sidequest_review(actor: Account, event: RegisterableEvent, *, now: datetime | None = None) -> bool:
    if actor.role in DIRECT_ROLES:
        return True
    if actor.role != Role.EVENT_COORDINATOR:
        return False
    from apps.events.scope import grant_context as event_context

    return selectors.has_permission(actor, "SIDEQUEST_REVIEW", context=event_context(event), now=now)


def require_reviewer(actor: Account, event: RegisterableEvent, *, now: datetime | None = None) -> str:
    """`REVIEW_ATTEMPTS`: Admin/SQM directly, Coordinator ONLY with live `SIDEQUEST_REVIEW` (AT-RBAC-19)."""
    if actor.role in DIRECT_ROLES:
        return "DIRECT"
    if actor.role == Role.EVENT_COORDINATOR and has_sidequest_review(actor, event, now=now):
        return "SIDEQUEST_REVIEW"
    raise forbidden(NOT_REVIEWER)


def reviewable_event_ids(actor: Account, *, now: datetime | None = None) -> list[int] | None:
    """Event IDs visible to `actor` under `REVIEW_ATTEMPTS` (`None` means unrestricted)."""
    if actor.role in DIRECT_ROLES:
        return None
    if actor.role != Role.EVENT_COORDINATOR:
        return []
    grants = list(selectors.listed_grants(actor, now=now).filter(permission="SIDEQUEST_REVIEW"))
    if any(g.scope_event_id is None and g.scope_lab_session_id is None for g in grants):
        return None
    return [g.scope_event_id for g in grants if g.scope_event_id is not None]


def attempt_visibility(
    actor: Account,
    *,
    attempt: Attempt,
    session: LabSession | None,
    event: RegisterableEvent,
    assigned: bool,
    window_minutes: int,
    now: datetime,
) -> str:
    """`VIEW_ATTEMPTS` (§C.3): 'FULL' (Admin, SQM, SIDEQUEST_REVIEW EC) or 'LIMITED' (Proctor/assigned EC)."""
    if has_sidequest_review(actor, event, now=now):
        return "FULL"
    if actor.role in (Role.EVENT_COORDINATOR, Role.VOLUNTEER):
        ctx = attempt_proctor_context(
            attempt, session=session, event=event, window_minutes=window_minutes, now=now
        )
        if selectors.has_permission(actor, "PROCTOR", context=ctx, now=now):
            return "LIMITED"
    if actor.role == Role.EVENT_COORDINATOR and assigned:
        return "LIMITED"
    raise forbidden(NOT_ATTEMPT_VIEWER)


def require_evidence_viewer(actor: Account, event: RegisterableEvent, *, now: datetime | None = None) -> str:
    """`VIEW_EVIDENCE` (§C.3): Admin, SQM, or Coordinator with live `SIDEQUEST_REVIEW` for the event."""
    if actor.role in DIRECT_ROLES:
        return "DIRECT"
    if actor.role == Role.EVENT_COORDINATOR and has_sidequest_review(actor, event, now=now):
        return "SIDEQUEST_REVIEW"
    raise forbidden(NOT_EVIDENCE_VIEWER)
