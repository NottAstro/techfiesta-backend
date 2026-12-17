"""Permission grants (Phase 2 Task 11; plan `docs/phase-2/TASK-11-IMPLEMENTATION-PLAN.md`).

- **Grant** (FR-RBAC-3a, 8, 9; C-2, C-4): who may grant what, who may hold what, one live grant per
  (account, permission), an optional expiry in the future. Audited `access.permission_granted`. Sessions stay.
- **Revoke** (FR-RBAC-8 "revocable at any time", FR-RBAC-16, NFR-SEC-2; C-1): sets `revoked_by` / `revoked_at`
  and deletes every session of the holder, so the next request is refused and a replayed cookie is rejected.
  Audited `access.permission_revoked` with the reason, if one was given.
- **Role change** (C-3): `revoke_ineligible_grants` revokes, in the caller's transaction, every live grant the
  new role may not hold, audited under the role change's correlation id. Sessions already end with the role.
- **Expiry sweep** (FR-RBAC-9, FR-AUD-1; C-7): `record_expired_grants` writes one `access.permission_expired`
  row per lapse. A lapsed grant is refused by the selector at `expires_at` whether or not the sweep has run.

Locking (C-5), one transaction per operation, in this order:
0. before any lock, an unlocked pre-check refuses a grant or revocation the actor's stored role can never
   make (the permission is not theirs to grant, or the target is themselves or outside their authority) with
   403, so a request that could only fail never queues behind, or crosses, another operation's row locks
   (security L-3);
1. the actor and target account rows in **ascending primary-key order**: target `FOR UPDATE`, actor
   `FOR SHARE`
   (the target alone would let two staff granting to each other deadlock; `FOR UPDATE` on the actor would
   deadlock with a suspension, whose audit insert takes `KEY SHARE` on the actor);
2. re-check the actor's state, security state and authority and the target's role, state and security state;
3. the grant rows `FOR UPDATE`;
4. insert, or set `revoked_by` / `revoked_at`; delete the holder's sessions (revoke); write the audit row.
Grants never change the active-Admin set (SD-71), so they take no active-Admin advisory lock.

Scope (4.3 CP-6, FR-RBAC-3c, plan 3.9, 10.1; SD-106 (5)). A grant may be scoped to one event. After step 2 a
scoped grant locks the event `FOR KEY SHARE` (G8) and, for an Event Coordinator, the Coordinator's live
assignment row `FOR SHARE` (G9): a concurrent unassignment is serialised, and the grant's own foreign-key
lock on the event is taken here rather than at commit. The grant rows come last (G10). An Event Coordinator's
Proctor grant **must** be scoped to an event they are effectively assigned to (400 `errors.scope` without a
scope), and the assignment is checked before anything about the event is read (H H-1), so every event the
Coordinator is not assigned to gets the same fixed 403. A Coordinator revokes only grants scoped to such an
event, unscoped ones included in the refusal. `apps.events` is imported lazily: `apps.access` never imports it
at module level.

Lab-session scope (4.8a, SQB-15). Only an Admin grants (ED-C17) and only PROCTOR may carry it. The session is
read before any lock for its existence and that it is not closed; the grant's own foreign key then takes the
session row `FOR KEY SHARE` at insert, after the grant rows (G10 before G12), so a grant never waits on a
lab-desk transaction.

The expiry sweep takes the holders' account rows `FOR KEY SHARE SKIP LOCKED` (ascending pk) before the grant
rows, the same order as grant and revoke (holder, then grant); a busy holder is retried next sweep.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from django.db import IntegrityError, connection, transaction
from django.db.models import CharField, Exists, OuterRef
from django.db.models.functions import Cast
from django.utils import timezone

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.accounts.passwords import participant_of
from apps.accounts.sessions import invalidate_account_sessions
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError, ErrorCode

from .capabilities import grantable_by, in_authority, role_may_hold
from .eligibility import NOT_ACTIVE, ROLE_CANNOT_HOLD, VOLUNTEER_NOT_APPROVED, ineligibility
from .models import PermissionGrant
from .selectors import STATUS_ACTIVE, grant_status, live_q

GRANT_TARGET_TYPE = "permission_grant"

EXPIRY_LOCK_NAME = "techfiesta.access.grant_expiry"
# Distinct from the active-Admin key (`accounts.admin_set.ADMIN_SET_LOCK_KEY`): the sweep never blocks, and is
# never blocked by, an Admin-set change.
EXPIRY_LOCK_KEY = int.from_bytes(hashlib.sha256(EXPIRY_LOCK_NAME.encode()).digest()[:8], "big", signed=True)


ONE_LIVE_PER_SCOPE = "access_grant_one_live_per_scope"  # the exclusion constraint of access.0002 (E-30)
# H H-1: fixed texts. A refusal for an event the Coordinator is not assigned to names no event and is
# byte-identical whether the event exists, is archived or is unknown.
GRANT_OWN_EVENTS_ONLY = "You may grant Proctor only on your own events."
# TD-39 (4.3 security review L-4): plan 3.9 keeps "the SideQuest Manager's Phase 2 rule unchanged", and that
# rule has no scope. A scope from a SideQuest Manager is refused before any event is read.
SCOPE_NOT_FOR_ROLE = "A SideQuest Manager's Proctor grants cover the whole platform; leave the scope out."
REVOKE_OWN_EVENTS_ONLY = "You may revoke Proctor grants only on your own events."
SCOPE_REQUIRED = (
    "Name one of your events: an Event Coordinator's Proctor grants are always for a single event."
)
ALREADY_HELD = "This account already holds this permission."


def _events():
    """`apps.events.scope`, imported on first use (the module level stays free of `apps.events`)."""
    from apps.events import scope

    return scope


def _forbidden(message: str) -> ApiError:
    return ApiError(ErrorCode.FORBIDDEN, message, status=403)


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors={field: message})


def _not_found(message: str) -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404)


def after_locks() -> None:
    """Called right after the actor and target rows are locked. A no-op; concurrency tests replace it."""


def _lock_actor_and_target(actor_id: int, target_id: int) -> tuple[Account | None, Account | None]:
    """Lock both rows in ascending primary-key order (target FOR UPDATE, actor FOR SHARE) and return them,
    each read in a fresh statement after its lock was granted. Either may be None (no such row)."""
    if not connection.in_atomic_block:
        raise RuntimeError("The grant locks must be taken inside a transaction.")
    table = connection.ops.quote_name(Account._meta.db_table)
    column = connection.ops.quote_name(Account._meta.pk.column)
    rows: dict[int, Account | None] = {}
    with connection.cursor() as cursor:
        for pk in sorted({actor_id, target_id}):
            mode = "FOR UPDATE" if pk == target_id else "FOR SHARE"
            cursor.execute(f"SELECT 1 FROM {table} WHERE {column} = %s {mode}", [pk])  # noqa: S608
            rows[pk] = Account.objects.filter(pk=pk).first()
    after_locks()
    return rows[actor_id], rows[target_id]


def _require_actor(actor: Account | None, permission: str) -> Account:
    """The actor, as stored now, must still be active and unrestricted (L-2: security state NONE, as the gate
    requires) and may grant and revoke `permission` (C-2)."""
    if actor is None or actor.state != AccountState.ACTIVE or actor.security_state != SecurityState.NONE:
        raise _forbidden("Your account may not do this.")
    if permission not in grantable_by(actor.role):
        raise _forbidden("You may not grant or revoke this permission.")
    return actor


def _precheck(actor: Account, permission: str, target_id: int, target_role: str | None) -> None:
    """Unlocked refusal of what the actor's role can never do, before any row lock is taken (security L-3).
    Advisory only: the checks under the locks decide. A missing target is left to the locked path."""
    if actor.pk == target_id:
        raise _forbidden("You may not change your own permissions.")
    if permission not in grantable_by(actor.role):
        raise _forbidden("You may not grant or revoke this permission.")
    if target_role is not None and not in_authority(actor.role, target_role):
        raise _forbidden("This account is outside your authority.")


def _precheck_grant_scope(actor: Account, scope_event_id: int | None) -> None:
    """Unlocked, for an Event Coordinator (SD-106 (5), H H-1): a scope is required, and the event must be one
    the Coordinator is effectively assigned to, judged before anything about the event is read. A SideQuest
    Manager may not scope at all (TD-39)."""
    if actor.role == Role.SIDEQUEST_MANAGER and scope_event_id is not None:
        raise _invalid("scope", SCOPE_NOT_FOR_ROLE)
    if actor.role != Role.EVENT_COORDINATOR:
        return
    if scope_event_id is None:
        raise _invalid("scope", SCOPE_REQUIRED)
    if not _events().is_assigned(actor.pk, scope_event_id):
        raise _forbidden(GRANT_OWN_EVENTS_ONLY)


def _precheck_revoke_scope(actor: Account, scope_event_id: int | None) -> None:
    """Unlocked, for an Event Coordinator (H H-1, SD-106 (5)): only a grant scoped to an event they are
    effectively assigned to; an unscoped grant is refused too."""
    if actor.role != Role.EVENT_COORDINATOR:
        return
    if scope_event_id is None or not _events().is_assigned(actor.pk, scope_event_id):
        raise _forbidden(REVOKE_OWN_EVENTS_ONLY)


def _require_target_in_authority(actor: Account, target: Account) -> None:
    if not in_authority(actor.role, target.role):
        raise _forbidden("This account is outside your authority.")


_INELIGIBLE_MESSAGES = {
    NOT_ACTIVE: "Only an active account can be granted a permission.",
    ROLE_CANNOT_HOLD: "An account with this role cannot hold this permission.",
    VOLUNTEER_NOT_APPROVED: "This Volunteer is not yet approved to hold a permission.",  # OD-31
}


def _require_eligible(target: Account, permission: str) -> None:
    """Who may hold the permission (C-2, FR-RBAC-8, OD-31). Every refusal names the account."""
    reason = ineligibility(target, permission)
    if reason is not None:
        raise _invalid("account_id", _INELIGIBLE_MESSAGES[reason])


def _grant_event_ref(grant: PermissionGrant) -> str:
    if grant.scope_event_id is not None:
        return grant.scope_event.ref
    if grant.scope_lab_session_id is not None:  # the session's SideQuest event (FR-RBAC-10)
        return grant.scope_lab_session.activity.event.ref
    return ""


def _subject(grant: PermissionGrant) -> dict:
    # N-9: the audit `participant` column names participant accounts only; a staff holder is on the grant
    # target and in metadata["holder_account_id"]. A scoped grant's row carries the event's public reference.
    return {
        "participant": participant_of(grant.account),
        "target": (GRANT_TARGET_TYPE, str(grant.pk)),
        "event_ref": _grant_event_ref(grant),
    }


def _metadata(grant: PermissionGrant, **extra) -> dict:
    meta = {
        "holder_account_id": grant.account_id,
        "account_id": grant.account_id,
        "permission": grant.permission,
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
    }
    if grant.scope_event_id is not None:  # plan 8: `scope` (absent for an unscoped grant, as before 4.3)
        meta["scope"] = {
            "type": "EVENT",
            "event_id": grant.scope_event_id,
            "event_ref": grant.scope_event.ref,
        }
    if grant.scope_lab_session_id is not None:
        meta["scope"] = {
            "type": "LAB_SESSION",
            "session_id": grant.scope_lab_session_id,
            "session_ref": grant.scope_lab_session.ref,
        }
    return {**meta, **extra}


def _live_grant_exists(
    target: Account,
    permission: str,
    scope_event_id: int | None,
    now: datetime,
    *,
    scope_lab_session_id: int | None = None,
) -> bool:
    """C-4, extended (E-19): a live grant of this (account, permission, scope), under the target row lock. The
    exclusion constraint `access_grant_one_live_per_scope` is the backstop (E-30)."""
    return (
        PermissionGrant.objects.select_for_update()
        .filter(
            live_q(now),
            account=target,
            permission=permission,
            scope_event_id=scope_event_id,
            scope_lab_session_id=scope_lab_session_id,
        )
        .exists()
    )


LAB_SESSION_PROCTOR_ONLY = "Only a Proctor grant may be limited to a lab session."
LAB_SESSION_ADMIN_ONLY = "Only an Admin may limit a grant to a lab session."
ONE_SCOPE_ONLY = "Name an event or a lab session, not both."


def _precheck_lab_session_scope(actor: Account, permission: str, scope_event_id, scope_lab_session_ref):
    """Unlocked checks of a lab-session scope (4.8a, SQB-15): returns the session row, or None when no such
    scope was asked for. Judged before any lock; the grant's foreign key is the backstop."""
    if scope_lab_session_ref is None:
        return None
    from apps.sidequest.models import LabSession

    if scope_event_id is not None:
        raise _invalid("scope", ONE_SCOPE_ONLY)
    if permission != "PROCTOR":
        raise _invalid("scope", LAB_SESSION_PROCTOR_ONLY)
    if actor.role != Role.ADMIN:
        raise _forbidden(LAB_SESSION_ADMIN_ONLY)
    session = LabSession.objects.select_related("activity__event").filter(ref=scope_lab_session_ref).first()
    if session is None:
        raise _invalid("scope.session_ref", "There is no such lab session.")
    if session.closed_at is not None:
        raise _invalid("scope.session_ref", "This lab session is closed.")
    return session


def _scope_event_under_locks(locked_actor: Account, scope_event_id: int):
    """G8 then G9 for a scoped grant, and the event rules (plan 3.9). Returns the event row, read after its
    lock. For an Event Coordinator the assignment is checked first, under its `FOR SHARE` lock, before
    anything about the event is read (H H-1); only then are existence, archive and SideQuest linkage
    judged."""
    from apps.events import locks
    from apps.events.models import RegisterableEvent

    if locked_actor.role == Role.SIDEQUEST_MANAGER:  # TD-39, again on the locked actor
        raise _invalid("scope", SCOPE_NOT_FOR_ROLE)
    locks.lock_rows(RegisterableEvent, [scope_event_id], locks.KEY_SHARE)  # G8: reads nothing about it
    if locked_actor.role == Role.EVENT_COORDINATOR and not _events().is_assigned_under_share_lock(
        locked_actor.pk, scope_event_id
    ):
        raise _forbidden(GRANT_OWN_EVENTS_ONLY)
    event = RegisterableEvent.objects.filter(pk=scope_event_id).first()
    if event is None:
        raise _invalid("scope.event_id", "There is no such event.")
    if event.archived_at is not None:
        raise _invalid("scope.event_id", "This event is archived.")
    if not event.requires_sidequest_linkage:
        raise _invalid(
            "scope.event_id", "This event does not use SideQuest, so a Proctor scope on it means nothing."
        )
    return event


def grant_permission(
    account_id: int,
    permission: str,
    *,
    reason: str,
    expires_at: datetime | None,
    scope_event_id: int | None = None,
    scope_lab_session_ref: str | None = None,
    actor: Account,
    source_address,
) -> PermissionGrant:
    target_role = Account.objects.filter(pk=account_id).values_list("role", flat=True).first()
    _precheck(actor, permission, account_id, target_role)  # a non-Admin is refused 403 here, before any write
    if not reason.strip():
        raise _invalid("reason", "A reason is required.")  # ED-C17 (SD-123)
    _precheck_grant_scope(actor, scope_event_id)
    lab_session = _precheck_lab_session_scope(actor, permission, scope_event_id, scope_lab_session_ref)
    if target_role is not None and not role_may_hold(target_role, permission):
        # Same refusal as under the lock, taken before it: an Admin is always "in authority", so without this
        # an Admin-to-Admin grant would reach the row locks and could cross another operation's (deadlock).
        raise _invalid("account_id", "An account with this role cannot hold this permission.")
    with transaction.atomic():
        locked_actor, target = _lock_actor_and_target(actor.pk, account_id)
        locked_actor = _require_actor(locked_actor, permission)
        if target is None:
            raise _not_found("There is no such account.")
        _require_target_in_authority(locked_actor, target)
        _require_eligible(target, permission)
        now = timezone.now()
        if expires_at is not None:
            expires_at = expires_at.astimezone(UTC)  # one offset in every payload and audit row
        if expires_at is not None and expires_at <= now:
            raise _invalid("expires_at", "The expiry must be in the future.")
        event = None
        if scope_event_id is not None:
            event = _scope_event_under_locks(locked_actor, scope_event_id)
        elif locked_actor.role == Role.EVENT_COORDINATOR:  # SD-106 (5), judged on the actor as stored now
            raise _invalid("scope", SCOPE_REQUIRED)
        if _live_grant_exists(
            target,
            permission,
            scope_event_id,
            now,
            scope_lab_session_id=lab_session.pk if lab_session else None,
        ):  # C-4, decided under the target lock
            raise _invalid("permission", ALREADY_HELD)
        try:
            with transaction.atomic():  # a savepoint: an exclusion violation must not poison the transaction
                grant = PermissionGrant.objects.create(
                    account=target,
                    permission=permission,
                    granted_by=locked_actor,
                    granted_at=now,
                    expires_at=expires_at,
                    scope_event=event,
                    scope_lab_session=lab_session,
                )
        except IntegrityError as exc:
            if constraint_name(exc) == ONE_LIVE_PER_SCOPE:  # E-30: a duplicate that passed the check above
                raise _invalid("permission", ALREADY_HELD) from exc
            raise
        audit.record(
            AuditAction.PERMISSION_GRANTED,
            actor=locked_actor,
            correlation_id=audit.new_correlation_id(),
            source_address=source_address,
            reason=reason,  # ED-C17 (SD-123)
            metadata=_metadata(grant),
            **_subject(grant),
        )
    return grant


def _end_grant(
    grant: PermissionGrant,
    *,
    actor: Account,
    now: datetime,
    correlation_id,
    reason: str,
    source_address,
    **extra,
) -> None:
    """Mark a locked, live grant revoked and audit it. Sessions are the caller's concern."""
    grant.revoked_by = actor
    grant.revoked_at = now
    grant.save(update_fields=["revoked_by", "revoked_at"])
    audit.record(
        AuditAction.PERMISSION_REVOKED,
        actor=actor,
        correlation_id=correlation_id,
        reason=reason,
        source_address=source_address,
        metadata=_metadata(grant, **extra),
        **_subject(grant),
    )


def revoke_permission(grant_id: int, *, reason: str, actor: Account, source_address) -> PermissionGrant:
    if not reason.strip():
        raise _invalid("reason", "A reason is required.")  # ED-C17 (SD-123)
    existing = (
        PermissionGrant.objects.filter(pk=grant_id)
        .values_list("account_id", "permission", "account__role", "scope_event_id", "scope_lab_session_id")
        .first()
    )
    if existing is None:
        raise _not_found("There is no such grant.")
    holder_id, permission, holder_role, scope_event_id, scope_lab_session_id = existing
    _precheck(actor, permission, holder_id, holder_role)
    _precheck_revoke_scope(actor, scope_event_id)
    with transaction.atomic():
        locked_actor, target = _lock_actor_and_target(actor.pk, holder_id)
        locked_actor = _require_actor(locked_actor, permission)
        if target is None:  # unreachable: grants protect their account from deletion
            raise _not_found("There is no such account.")
        _require_target_in_authority(locked_actor, target)
        if locked_actor.role == Role.EVENT_COORDINATOR:
            # G8 then G9 (H H-1): the grant's scope is immutable, so the event read before the lock is the one
            # to check; the assignment is read under `FOR SHARE` so a concurrent unassignment is serialised.
            if scope_event_id is None or not _coordinator_assigned_under_locks(locked_actor, scope_event_id):
                raise _forbidden(REVOKE_OWN_EVENTS_ONLY)
        grant = (
            PermissionGrant.objects.select_for_update(of=("self",))
            .filter(pk=grant_id)
            .select_related("account", "scope_event", "scope_lab_session")
            .first()
        )
        if grant is None:
            raise _not_found("There is no such grant.")
        if (grant.account_id, grant.permission, grant.scope_event_id, grant.scope_lab_session_id) != (
            holder_id,
            permission,
            scope_event_id,
            scope_lab_session_id,
        ):
            # I-4, defence in depth: the row locked is not the one the locks and checks above were taken for.
            raise _invalid("grant_id", "This grant changed while it was being revoked. Reload and try again.")
        now = timezone.now()
        if grant_status(grant, now) != STATUS_ACTIVE:
            raise _invalid("grant_id", "This grant is not live: it was revoked or has expired.")
        _end_grant(
            grant,
            actor=locked_actor,
            now=now,
            correlation_id=audit.new_correlation_id(),
            reason=reason,
            source_address=source_address,
        )
        invalidate_account_sessions(target)  # NFR-SEC-2, FR-RBAC-16: the actor's own sessions are untouched
    return grant


def _coordinator_assigned_under_locks(coordinator: Account, event_id: int) -> bool:
    from apps.events import locks
    from apps.events.models import RegisterableEvent

    locks.lock_rows(RegisterableEvent, [event_id], locks.KEY_SHARE)  # G8, in order before G9
    return _events().is_assigned_under_share_lock(coordinator.pk, event_id)


def revoke_ineligible_grants(
    account: Account, *, actor: Account, correlation_id, reason: str, source_address
) -> int:
    """Role change (C-3): revoke every live grant of `account` that its current role may not hold. Runs in the
    caller's transaction with the account row locked; the caller ends the sessions. Returns the count."""
    return _revoke_live_grants(
        account,
        keep=lambda permission: role_may_hold(account.role, permission),
        cause="role_change",
        actor=actor,
        correlation_id=correlation_id,
        reason=reason,
        source_address=source_address,
    )


def revoke_all_grants(
    account: Account, *, actor: Account, correlation_id, reason: str, source_address
) -> int:
    """Suspension (owner decision of 17 December 2026, N-6): revoke every live grant of `account`, so that
    reinstatement revives none. Same contract as `revoke_ineligible_grants`."""
    return _revoke_live_grants(
        account,
        keep=lambda permission: False,
        cause="suspension",
        actor=actor,
        correlation_id=correlation_id,
        reason=reason,
        source_address=source_address,
    )


def _revoke_live_grants(account: Account, *, keep, cause: str, actor, correlation_id, reason, source_address):
    now = timezone.now()
    grants = PermissionGrant.objects.select_for_update().filter(live_q(now), account=account).order_by("pk")
    revoked = 0
    for grant in grants:
        if keep(grant.permission):
            continue
        grant.account = account
        _end_grant(
            grant,
            actor=actor,
            now=now,
            correlation_id=correlation_id,
            reason=reason,
            source_address=source_address,
            cause=cause,
        )
        revoked += 1
    return revoked


def _lock_holders_for_audit(holder_ids: list[int]) -> list[int]:
    """Lock these account rows `FOR KEY SHARE SKIP LOCKED` in ascending pk order (the mode an audit insert's
    foreign key takes); return the ids actually locked. Inside the caller's transaction."""
    if not holder_ids:
        return []
    table = connection.ops.quote_name(Account._meta.db_table)
    column = connection.ops.quote_name(Account._meta.pk.column)
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {column} FROM {table} WHERE {column} = ANY(%s)"  # noqa: S608
            f" ORDER BY {column} FOR KEY SHARE SKIP LOCKED",
            [holder_ids],
        )
        return [row[0] for row in cursor.fetchall()]


def record_expired_grants(*, now: datetime | None = None) -> int:
    """Audit each lapsed, unrevoked grant once (`access.permission_expired`, actor SYSTEM). Returns the count.

    Sweepers serialise on a transaction-level advisory lock. The holders' account rows are locked first
    (`FOR KEY SHARE SKIP LOCKED`, ascending pk), then candidates `FOR UPDATE SKIP LOCKED`,
    and each is re-checked with a **new statement** for an existing expiry row, so a stale snapshot taken
    before another sweeper committed can never write a duplicate. Sessions and grant columns are untouched.
    """
    written = 0
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [EXPIRY_LOCK_KEY])
        now = now or timezone.now()
        audited = AuditLog.objects.filter(
            action=AuditAction.PERMISSION_EXPIRED,
            target_type=GRANT_TARGET_TYPE,
            target_id=Cast(OuterRef("pk"), CharField()),
        )
        lapsed = PermissionGrant.objects.filter(revoked_at__isnull=True, expires_at__lte=now).exclude(
            Exists(audited)  # keeps the scan to new lapses; the recheck below is the authority
        )
        # Lock order (S1): holder rows first (KEY SHARE, ascending pk, a busy holder is skipped until the next
        # sweep), then the grant rows. A revoke takes the holder and then the grant, so the two never cross.
        holder_ids = sorted(set(lapsed.values_list("account_id", flat=True)))
        free_holders = _lock_holders_for_audit(holder_ids)
        candidates = list(
            lapsed.filter(account_id__in=free_holders)
            .select_for_update(skip_locked=True, of=("self",))
            .select_related("account", "scope_event", "scope_lab_session")
            .order_by("expires_at", "pk")
        )
        for grant in candidates:
            if AuditLog.objects.filter(
                action=AuditAction.PERMISSION_EXPIRED, target_type=GRANT_TARGET_TYPE, target_id=str(grant.pk)
            ).exists():
                continue
            audit.record(
                AuditAction.PERMISSION_EXPIRED,
                actor=audit.SYSTEM,
                correlation_id=audit.new_correlation_id(),
                metadata=_metadata(grant),
                **_subject(grant),
            )
            written += 1
    return written
