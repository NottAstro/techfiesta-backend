"""Event staff assignments (SRS FR-CFG-5, FR-RBAC-6, FR-REG-25; TB-07; plan §3.7).

An Admin assigns Event Coordinators and Volunteers. An Event Coordinator assigns and removes Volunteers on
the events assigned to that Coordinator (FR-REG-25). Removal is soft. The account must be ACTIVE with security
state NONE when assigned (E-10 judges it again on every use).

Locks (E-24, E-32): the actor and any assignment target `FOR SHARE` (G1, ascending pk), the event `FOR NO KEY
UPDATE` (G8), then the assignment row (G9). `account_id` and `event_id` are never updated: a removal only sets
`removed_at` and `removed_by`, so it never takes a foreign-key lock on the assigned account (§3.7, R3).
"""

from __future__ import annotations

import uuid

from django.db import transaction
from django.db.models.functions import Now

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit import service as audit
from apps.audit.actions import AuditAction

from . import integrity, lifecycle, locks, scope, validation
from .config_versions import bump_version
from .models import EventStaffAssignment, RegisterableEvent, StaffKind

ASSIGNABLE_ROLES = {Role.EVENT_COORDINATOR: StaffKind.EVENT_COORDINATOR, Role.VOLUNTEER: StaffKind.VOLUNTEER}
COORDINATOR_VOLUNTEERS_ONLY = "An Event Coordinator may assign and remove Volunteers only."
AUDIT_TARGET = "event_staff_assignment"


def is_effective(assignment: EventStaffAssignment, account: Account) -> bool:
    """E-10: live, the account's role equals the kind, the account is ACTIVE and its security state NONE."""
    return (
        assignment.removed_at is None
        and account.role == assignment.kind
        and account.state == AccountState.ACTIVE
        and account.security_state == SecurityState.NONE
    )


def assignments_of(event_id: int, *, include_removed: bool = False) -> list[EventStaffAssignment]:
    rows = EventStaffAssignment.objects.filter(event_id=event_id).select_related("account")
    if not include_removed:
        rows = rows.filter(removed_at__isnull=True)
    return list(rows.order_by("kind", "account__full_name", "pk"))


def _require_event(event_id: int) -> RegisterableEvent:
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise validation.not_found("There is no such event.")
    return event


def assign(
    event_id: int,
    account_id: int,
    *,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> EventStaffAssignment:
    reason_text = validation.reason(reason, required=False)
    _require_event(event_id)  # unknown event: 404, before anything else
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk, also=(account_id,))  # G1: actor and target, FOR SHARE
        event = locks.lock_event(event_id)  # G8
        if event is None:
            raise validation.not_found("There is no such event.")
        if stored.role != Role.ADMIN and not scope.is_assigned(stored.pk, event.pk):
            raise validation.forbidden(scope.OWN_EVENTS_ONLY)  # before anything about the target
        target = Account.objects.filter(pk=account_id).first()
        if target is None:
            raise validation.not_found("There is no such account.")
        if stored.role != Role.ADMIN and target.role != Role.VOLUNTEER:
            raise validation.forbidden(COORDINATOR_VOLUNTEERS_ONLY)
        lifecycle.require_editable(event)
        if target.role not in ASSIGNABLE_ROLES:
            raise validation.field_error(
                "account_id", "Only Event Coordinators and Volunteers can be assigned."
            )
        if target.state != AccountState.ACTIVE or target.security_state != SecurityState.NONE:
            raise validation.field_error(
                "account_id", "Only an active account with no pending security step can be assigned."
            )
        kind = ASSIGNABLE_ROLES[target.role]
        assignment = integrity.guarded(
            lambda: EventStaffAssignment.objects.create(
                event=event, account=target, kind=kind, assigned_by=stored
            )
        )
        bump_version(event)
        audit.record(
            AuditAction.EVENT_ASSIGNED,
            actor=stored,
            correlation_id=correlation_id,
            target=(AUDIT_TARGET, str(assignment.pk)),
            event_ref=event.ref,
            reason=reason_text,
            source_address=source_address,
            metadata={"account_id": target.pk, "kind": kind},
        )
    return assignment


def unassign(
    event_id: int,
    assignment_id: int,
    *,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> EventStaffAssignment:
    reason_text = validation.reason(reason, required=False)
    _require_event(event_id)
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk)  # G1: the actor only (the assigned account is never referenced)
        event = locks.lock_event(event_id)  # G8
        if event is None:
            raise validation.not_found("There is no such event.")
        if stored.role != Role.ADMIN and not scope.is_assigned(stored.pk, event.pk):
            raise validation.forbidden(scope.OWN_EVENTS_ONLY)
        if not locks.lock_rows(EventStaffAssignment, [assignment_id], locks.NO_KEY_UPDATE):  # G9
            raise validation.not_found("There is no such assignment.")
        assignment = EventStaffAssignment.objects.get(pk=assignment_id)
        if assignment.event_id != event.pk:
            raise validation.not_found("There is no such assignment.")
        if stored.role != Role.ADMIN and assignment.kind != StaffKind.VOLUNTEER:
            raise validation.forbidden(COORDINATOR_VOLUNTEERS_ONLY)
        lifecycle.require_editable(event)
        if assignment.removed_at is not None:
            raise validation.field_error("assignment_id", "This assignment was already removed.")
        EventStaffAssignment.objects.filter(pk=assignment.pk).update(removed_at=Now(), removed_by=stored)
        bump_version(event)
        audit.record(
            AuditAction.EVENT_UNASSIGNED,
            actor=stored,
            correlation_id=correlation_id,
            target=(AUDIT_TARGET, str(assignment.pk)),
            event_ref=event.ref,
            reason=reason_text,
            source_address=source_address,
            metadata={
                "account_id": assignment.account_id,
                "kind": assignment.kind,
                "assigned_by": assignment.assigned_by_id,
            },
        )
    assignment.refresh_from_db()
    return assignment
