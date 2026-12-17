"""Staff accounts (Phase 2 Task 10; plan `docs/phase-2/TASK-10-IMPLEMENTATION-PLAN.md`).

T10-A: creation and listing. T10-B: suspension, reinstatement, role change, the last-Admin guard.
- **Create** (FR-RBAC-2, FR-RBAC-7, FR-RBAC-14a, FR-RBAC-14d; TB-32, I-13): Admin creates any non-participant
  role; an Event Coordinator creates Volunteers only (OD-11). The account is `ACTIVE`, `STAFF`,
  `PENDING_PASSWORD_SETUP`, with an unusable password; the setup-link email is queued in the same transaction
  and minted by the worker when sent (TB-47). Audited `account_created` and `setup_link_issued` under one
  correlation id; no credential is ever returned or recorded.
- **List** (D-4, D-5): Admin sees every account; an Event Coordinator sees Volunteers only, whatever filter is
  sent. Results use the strict summary allowlist (`account_summary`).
- **Suspend / reinstate** (D-3, D-11, OD-29): Admin, any account; an Event Coordinator, Volunteers only. A
  reason is required. Suspension takes `ACTIVE → SUSPENDED`, revokes every issued credential
  (`passwords.revoke_issued_credentials`) and every live permission grant (N-6), ends every session and is
  audited, all in one transaction.
  Reinstatement takes `SUSPENDED → ACTIVE` and writes nothing else: it never clears a security state and never
  revives a revoked credential.
- **Role change** (TB-32, D-8): Admin only, staff accounts and staff roles only, with a reason; the same role
  is refused without writing anything; every session ends, so the new role applies from the next sign-in.
  Task 11 (C-3): every live permission grant the new role may not hold is revoked in the same transaction.
- **No self-suspension, no self-role-change** (AUD-24, owner ruling 2026-12-09): refused 403 `FORBIDDEN`.
  A self force-reset and a self setup link stay allowed.
- **Last-Admin guard** (TB-69, D-1, D-2, D-7): every operation here that can change the active-Admin set takes
  `lock_admin_set()` first, then the target row; suspending or demoting the last active Admin is refused 409.
Scope is decided here, on the server, from the acting account **re-read under the lock** (AUD-30: a demoted,
suspended or restricted actor whose request queued is refused 403, and the audit `actor_role` is the re-read
role); the request never names the actor, and its `role` is only a requested value that this module checks.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.access import services as access_services
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from .. import passwords, purge_hooks
from ..admin_set import guard_last_active_admin, lock_admin_set
from ..email_domain import college_email_required, is_college_email
from ..integrity import violated_fields
from ..models import Account, AccountState, ParticipantType, Role, SecurityState
from ..serializers import EMAIL_TAKEN
from ..sessions import invalidate_account_sessions
from .actors import current_actor

# ED-C16 (SD-122, supersedes OD-11): only an Admin creates, lists, suspends, reinstates or changes
# staff accounts.
MANAGER_ROLES = frozenset({Role.ADMIN})  # who may suspend or reinstate (AUD-30)
SELF_SUSPEND_MESSAGE = "You cannot suspend your own account."  # AUD-24
SELF_ROLE_MESSAGE = "You cannot change your own role."  # AUD-24
# SD-121, owner policy 2026-12-11: only the President and the Vice President hold Admin accounts. A code
# constant, deliberately not an Admin-editable setting, so no Admin can raise it.
MAX_ADMIN_ACCOUNTS = 2
ADMIN_CAP_MESSAGE = "At most two Admin accounts may exist (owner policy: President and Vice President only)."


def count_admin_accounts() -> int:
    """Admin accounts that count against the cap: role ADMIN, any state but SUSPENDED (so an ACTIVE Admin
    still pending password setup counts)."""
    return Account.objects.filter(role=Role.ADMIN).exclude(state=AccountState.SUSPENDED).count()


def guard_admin_cap() -> None:
    """Refuse (409) adding one more counted Admin when the cap is reached (SD-121).

    Call under `lock_admin_set()` (D-2), before any write, email or session change. Not audited, like every
    other refusal in this module."""
    if count_admin_accounts() >= MAX_ADMIN_ACCOUNTS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, ADMIN_CAP_MESSAGE, status=409, errors={"role": ADMIN_CAP_MESSAGE}
        )


def require_college_email(email: str, field: str) -> None:
    """D2 (owner decision of 17 December 2026): a new or promoted Admin holds a college address. Existing
    Admin accounts are untouched: nothing here is checked at sign-in."""
    if not is_college_email(email):
        raise _invalid(field, college_email_required())


def _forbidden(message: str) -> ApiError:
    return ApiError(ErrorCode.FORBIDDEN, message, status=403)


def creatable_roles(actor: Account) -> frozenset[str]:
    """Roles `actor` may create: Admin any staff role (FR-RBAC-2, 7); nobody else (ED-C16)."""
    if actor.role == Role.ADMIN:
        return frozenset(Role.values) - {Role.PARTICIPANT}
    return frozenset()


def create_account_with_setup_link(
    email: str, name: str, role: str, phone: str, *, actor, source_address: str | None, trigger: str
) -> Account:
    """Create a staff account pending password setup, audit it and queue its setup-link email (FR-RBAC-14a,
    14d, 14m). Must run inside the caller's transaction, after `lock_admin_set()` when `role` is Admin.
    `actor` is an Account, or `audit.SYSTEM` for `create_first_admin`."""
    correlation_id = audit.new_correlation_id()
    account = Account.objects.create_staff_account(email, full_name=name, role=role, mobile=phone)
    target = ("account", str(account.pk))
    audit.record(
        AuditAction.ACCOUNT_CREATED,
        actor=actor,
        correlation_id=correlation_id,
        target=target,
        new_status=AccountState.ACTIVE,
        source_address=source_address,
        metadata={"role": role, "mechanism": "setup_link"},
    )
    audit.record(
        AuditAction.SETUP_LINK_ISSUED,
        actor=actor,
        correlation_id=correlation_id,
        target=target,
        new_status=SecurityState.PENDING_PASSWORD_SETUP,
        source_address=source_address,
    )
    queue_email(Template.STAFF_SETUP_LINK, account=account, trigger=trigger, correlation_id=correlation_id)
    return account


def create_staff_account(data: dict, *, actor: Account, source_address: str | None) -> Account:
    role = data["role"]
    if role not in creatable_roles(actor):
        raise _forbidden("You may not create an account with this role.")
    try:
        with transaction.atomic():
            if role == Role.ADMIN:
                lock_admin_set()  # D-2: the first lock (the cap is counted under it, SD-121)
            # AUD-30: the actor as stored now, after the first lock; scope and audit use this instance.
            actor = current_actor(actor.pk, roles=MANAGER_ROLES)
            if role not in creatable_roles(actor):
                raise _forbidden("You may not create an account with this role.")
            if role == Role.ADMIN:
                require_college_email(data["email"], "email")  # D2
                guard_admin_cap()  # SD-121
            account = create_account_with_setup_link(
                data["email"],
                data["name"],
                role,
                data.get("phone", ""),
                actor=actor,
                source_address=source_address,
                trigger="staff.created",
            )
    except IntegrityError as exc:  # a concurrent creation took the email after validation
        if "email" not in violated_fields(exc):
            raise
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, "The request is invalid.", status=400, errors={"email": EMAIL_TAKEN}
        ) from exc
    return account


def list_accounts(filters: dict, *, actor: Account) -> QuerySet[Account]:
    if actor.role != Role.ADMIN:  # the view admits Admins only (ED-C16); checked again here
        raise _forbidden("Only an Admin may list accounts.")
    accounts = Account.objects.all()
    if filters.get("role"):
        accounts = accounts.filter(role=filters["role"])
    if filters.get("state"):
        accounts = accounts.filter(state=filters["state"])
    query = (filters.get("q") or "").strip()
    if query:
        accounts = accounts.filter(
            Q(full_name__icontains=query)
            | Q(email__icontains=query)
            | Q(sap_id__icontains=query)
            | Q(unique_user_id__icontains=query)
        )
    return accounts.order_by("created_at", "pk")


# --- T10-B: suspension, reinstatement, role change -------------------------------------------------------


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors={field: message})


def _locked_target(account_id: int, *, actor: Account, roles: frozenset[str]) -> tuple[Account, Account]:
    """The active-Admin lock, then the acting account re-read as stored now (AUD-30: it must still be active,
    unrestricted and hold one of `roles`), then the target row, then the Coordinator scope on the stored rows
    (D-4). Returns `(actor, target)`: the caller uses the re-read actor for scope and audit, never the
    request-start instance."""
    lock_admin_set()
    actor = current_actor(actor.pk, roles=roles)
    target = Account.objects.select_for_update().filter(pk=account_id).first()
    if target is None:
        raise ApiError(ErrorCode.NOT_FOUND, "There is no such account.", status=404)
    purge_hooks.refuse_if_purged(target)  # 4.15b PG-25
    return actor, target


def _subject(target: Account) -> dict:
    return {"participant": passwords.participant_of(target), "target": ("account", str(target.pk))}


def suspend(account_id: int, *, reason: str, actor: Account, source_address: str | None) -> Account:
    """Suspend `account_id` (D-3, D-11). AUD-24, owner ruling 2026-12-09: nobody may suspend their own
    account; refused 403 before any lock, write, session change or audit record (a refusal is not audited
    here, like every other refusal in this module)."""
    if account_id == actor.pk:
        raise _forbidden(SELF_SUSPEND_MESSAGE)
    now = timezone.now()
    with transaction.atomic():
        actor, target = _locked_target(account_id, actor=actor, roles=MANAGER_ROLES)
        if target.state != AccountState.ACTIVE:  # §6.1: only ACTIVE → SUSPENDED
            raise _invalid("account", "Only an active account can be suspended.")
        guard_last_active_admin(target)  # TB-69
        revoked = passwords.revoke_issued_credentials(target, now=now)  # D-11
        target.state = AccountState.SUSPENDED
        target.save(update_fields=["state", "updated_at"])
        invalidate_account_sessions(target)  # NFR-SEC-2
        correlation_id = audit.new_correlation_id()
        audit.record(
            AuditAction.ACCOUNT_SUSPENDED,
            actor=actor,
            correlation_id=correlation_id,
            reason=reason,
            previous_status=AccountState.ACTIVE,
            new_status=AccountState.SUSPENDED,
            source_address=source_address,
            metadata={"revoked": revoked},
            **_subject(target),
        )
        # N-6 (17 December 2026): the grants end with the suspension; reinstatement does not revive them.
        access_services.revoke_all_grants(
            target, actor=actor, correlation_id=correlation_id, reason=reason, source_address=source_address
        )
    return target


def reinstate(account_id: int, *, reason: str, actor: Account, source_address: str | None) -> Account:
    with transaction.atomic():
        actor, target = _locked_target(account_id, actor=actor, roles=MANAGER_ROLES)
        if target.state != AccountState.SUSPENDED:
            raise _invalid("account", "Only a suspended account can be reinstated.")
        if target.role == Role.ADMIN:
            guard_admin_cap()  # SD-121: a suspended Admin is not counted until reinstated
        target.state = AccountState.ACTIVE  # the state only: security state and credentials untouched
        target.save(update_fields=["state", "updated_at"])
        audit.record(
            AuditAction.ACCOUNT_REINSTATED,
            actor=actor,
            correlation_id=audit.new_correlation_id(),
            reason=reason,
            previous_status=AccountState.SUSPENDED,
            new_status=AccountState.ACTIVE,
            source_address=source_address,
            **_subject(target),
        )
    return target


def change_role(
    account_id: int, *, role: str, reason: str, actor: Account, source_address: str | None
) -> Account:
    """Change a staff role (TB-32, D-8). AUD-24, owner ruling 2026-12-09: nobody may change their own role;
    refused 403 before any lock, write, session change or audit record."""
    if actor.role != Role.ADMIN:  # the view admits Admins only; checked again here (OD-11)
        raise _forbidden("Only an Admin may change a role.")
    if account_id == actor.pk:
        raise _forbidden(SELF_ROLE_MESSAGE)
    if role == Role.PARTICIPANT:
        raise _invalid("role", "Only staff roles can be assigned.")
    with transaction.atomic():
        actor, target = _locked_target(account_id, actor=actor, roles=frozenset({Role.ADMIN}))
        if target.participant_type != ParticipantType.STAFF:
            raise _invalid("account", "Only staff accounts have staff roles.")
        if target.role == role:  # D-8: nothing written, no audit, sessions kept
            raise _invalid("role", "The account already has this role.")
        if role == Role.ADMIN:
            require_college_email(target.email, "role")  # D2
        if role != Role.ADMIN:
            guard_last_active_admin(target)  # a demotion of the last active Admin (TB-69)
        elif target.state != AccountState.SUSPENDED:
            guard_admin_cap()  # SD-121: a promotion adds a counted Admin (a suspended one: at reinstatement)
        previous = target.role
        target.role = role
        target.save(update_fields=["role", "updated_at"])
        invalidate_account_sessions(target)  # NFR-SEC-2, FR-RBAC-16
        correlation_id = audit.new_correlation_id()
        audit.record(
            AuditAction.ROLE_ASSIGNED,
            actor=actor,
            correlation_id=correlation_id,
            reason=reason,
            previous_status=previous,
            new_status=role,
            source_address=source_address,
            **_subject(target),
        )
        # C-3: a grant the new role may not hold is revoked with the role, under the same correlation id.
        access_services.revoke_ineligible_grants(
            target, actor=actor, correlation_id=correlation_id, reason=reason, source_address=source_address
        )
        # O-9 (4.12b2 §D.4): end any downstream role-dependent assignments in the same transaction.
        from . import role_change_releasers

        role_change_releasers.run_all(
            target,
            previous_role=previous,
            new_role=role,
            actor=actor,
            correlation_id=correlation_id,
            reason=reason,
            source_address=source_address,
        )
    return target
