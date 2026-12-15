"""Stall operator assignments and single stall context resolver (4.12b2 §D.3, §D.4; ED-C16, O-2..O-9).

Locks:
- `assign`: G1 accounts `FOR SHARE` ascending (`lock_accounts_share(actor_id, target_id)`), then
  G11 stall `FOR SHARE`, then INSERT.
- `end`: G1 actor `FOR SHARE`, then G11 assignment `FOR NO KEY UPDATE`.
- `end_assignments_on_role_change`: invoked inside `accounts.services.staff_accounts.change_role`
  under G1 target `FOR UPDATE`; takes G11 live assignment `FOR NO KEY UPDATE`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from apps.accounts.models import Account, AccountState, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import validation as v
from apps.ledger import clock, engine, keys

from .. import integrity, locks, selectors
from ..models import StallOperator, Vendor
from .stalls import ADMINS, clean_ref, lock_accounts_share


@dataclass(frozen=True)
class StallContext:
    """Resolved stall + caller role (`PRIMARY` Vendor account holder or `OPERATOR` Volunteer)."""

    PRIMARY = "PRIMARY"
    OPERATOR = "OPERATOR"

    vendor: Vendor
    role: str
    assignment: StallOperator | None = None


def stall_context(account: Account) -> StallContext:
    """Single source of truth for which stall an authenticated caller may act for (O-4)."""
    if account.role == Role.VENDOR:
        vendor = selectors.stall_of(account.pk)
        if vendor is None:
            raise _forbidden_stall()
        return StallContext(vendor=vendor, role=StallContext.PRIMARY, assignment=None)
    if account.role == Role.VOLUNTEER:
        row = (
            StallOperator.objects.select_related("vendor")
            .filter(account_id=account.pk, ended_at__isnull=True)
            .first()
        )
        if row is None:
            from ..errors import forbidden

            raise forbidden("This Volunteer has no live stall assignment.")
        return StallContext(vendor=row.vendor, role=StallContext.OPERATOR, assignment=row)
    from ..errors import forbidden

    raise forbidden("This account cannot operate a stall.")


def _forbidden_stall():
    from ..errors import forbidden

    return forbidden("This account has no stall.")


def operator_json(row: StallOperator) -> dict:
    return {
        "ref": row.ref,
        "account": {
            "id": row.account_id,
            "full_name": row.account.full_name,
            "state": row.account.state,
        },
        "assigned_at": row.assigned_at.isoformat(),
        "ended_at": None if row.ended_at is None else row.ended_at.isoformat(),
    }


def list_for_vendor(*, vendor_ref: str) -> list[dict]:
    ref = clean_ref(vendor_ref, "vendor")
    from ..errors import not_found

    vendor = Vendor.objects.filter(ref=ref).first()
    if vendor is None:
        raise not_found("There is no such stall.")
    rows = (
        StallOperator.objects.select_related("account")
        .filter(vendor_id=vendor.pk)
        .order_by("-assigned_at", "-id")
    )
    return [operator_json(row) for row in rows]


def assign(*, actor_id: int, vendor_ref: str, data: dict, correlation_id: uuid.UUID) -> StallOperator:
    """Assign a non-deleted Volunteer account to operate `vendor_ref` (ED-C16, O-2, O-9)."""
    from ..errors import invalid

    vendor_ref = clean_ref(vendor_ref, "vendor")
    account_id = data.get("account_id")
    if isinstance(account_id, bool) or not isinstance(account_id, int) or not 1 <= account_id <= 2**62:
        raise invalid("account_id", "Send the id of a Volunteer account.")
    reason = v.reason(data.get("reason"), required=True)
    return engine.run(lambda: _assign(actor_id, vendor_ref, account_id, reason, correlation_id))


def _assign(
    actor_id: int, vendor_ref: str, account_id: int, reason: str, correlation_id: uuid.UUID
) -> StallOperator:
    from ..errors import conflict, not_found

    vendor0 = Vendor.objects.filter(ref=vendor_ref).first()
    if vendor0 is None:
        raise not_found("There is no such stall.")
    with transaction.atomic():
        lock_accounts_share(actor_id, account_id)  # G1 ascending
        actor = current_actor(actor_id, roles=ADMINS)
        target = Account.objects.filter(pk=account_id).first()
        if target is None:
            raise not_found("There is no such account.", "account_id")
        if target.state == AccountState.REJECTED or target.role != Role.VOLUNTEER:
            raise conflict("account_id", "Only non-rejected Volunteer accounts can be assigned to a stall.")
        if Vendor.objects.filter(account_id=target.pk).exists():
            raise conflict("account_id", "That account already has a stall.")
        locks.lock_vendor(vendor0.pk, locks.SHARE)  # G11
        vendor = Vendor.objects.get(pk=vendor0.pk)
        if StallOperator.objects.filter(account_id=target.pk, ended_at__isnull=True).exists():
            raise conflict("account_id", "This Volunteer already has a live stall assignment.")
        try:
            with transaction.atomic():
                row = StallOperator.objects.create(
                    ref=keys.new_ref("SO-"),
                    vendor=vendor,
                    account=target,
                    assigned_by=actor,
                    assigned_at=clock.posting_instant(),
                    assign_reason=reason,
                )
        except IntegrityError as exc:
            refusal = integrity.refusal_for(exc)
            if refusal is not None:
                raise refusal from exc
            raise
        audit.record(
            AuditAction.REDEMPTION_OPERATOR_ASSIGNED,
            actor=actor,
            correlation_id=correlation_id,
            reason=reason,
            target=("vendor", vendor.ref),
            metadata={"operator": row.ref, "account_id": target.pk},
        )
        return StallOperator.objects.select_related("account").get(pk=row.pk)


def end(
    *,
    actor_id: int,
    vendor_ref: str,
    operator_ref: str,
    reason: object,
    correlation_id: uuid.UUID,
) -> tuple[StallOperator, bool]:
    """End a live stall operator assignment with a required reason; replay returns `(row, True)`."""
    vendor_ref = clean_ref(vendor_ref, "vendor")
    operator_ref = clean_ref(operator_ref, "operator")
    text = v.reason(reason, required=True)
    return engine.run(lambda: _end(actor_id, vendor_ref, operator_ref, text, correlation_id))


def _end(
    actor_id: int, vendor_ref: str, operator_ref: str, reason: str, correlation_id: uuid.UUID
) -> tuple[StallOperator, bool]:
    from ..errors import not_found

    vendor0 = Vendor.objects.filter(ref=vendor_ref).first()
    if vendor0 is None:
        raise not_found("There is no such stall.")
    row0 = StallOperator.objects.filter(vendor_id=vendor0.pk, ref=operator_ref).first()
    if row0 is None:
        raise not_found("There is no such operator assignment at this stall.")
    with transaction.atomic():
        lock_accounts_share(actor_id)  # G1
        actor = current_actor(actor_id, roles=ADMINS)
        locks.lock_operator(row0.pk, locks.NO_KEY_UPDATE)  # G11
        row = StallOperator.objects.select_related("account").get(pk=row0.pk)
        if row.ended_at is not None:
            return row, True
        now = clock.posting_instant()
        StallOperator.objects.filter(pk=row.pk).update(ended_at=now, ended_by=actor, end_reason=reason)
        audit.record(
            AuditAction.REDEMPTION_OPERATOR_ENDED,
            actor=actor,
            correlation_id=correlation_id,
            reason=reason,
            target=("vendor", vendor0.ref),
            metadata={"operator": row.ref, "account_id": row.account_id, "cause": "admin"},
        )
        row.refresh_from_db()
        return row, False


def end_assignments_on_role_change(
    target: Account,
    *,
    previous_role: str,
    new_role: str,
    actor: Account,
    correlation_id: uuid.UUID,
    reason: str,
    source_address: str | None,
) -> None:
    """Registered in `accounts.services.role_change_releasers` (O-9). Runs inside `change_role` under G1."""
    if previous_role == new_role == Role.VOLUNTEER:
        return
    row0 = (
        StallOperator.objects.select_related("vendor")
        .filter(account_id=target.pk, ended_at__isnull=True)
        .first()
    )
    if row0 is None:
        return
    locks.lock_operator(row0.pk, locks.NO_KEY_UPDATE)  # G11 (after G1 target lock)
    row = StallOperator.objects.select_related("vendor").filter(pk=row0.pk, ended_at__isnull=True).first()
    if row is None:
        return
    StallOperator.objects.filter(pk=row.pk).update(
        ended_at=clock.posting_instant(), ended_by=actor, end_reason="Role changed"
    )
    audit.record(
        AuditAction.REDEMPTION_OPERATOR_ENDED,
        actor=actor,
        correlation_id=correlation_id,
        reason="Role changed",
        target=("vendor", row.vendor.ref),
        source_address=source_address,
        metadata={"operator": row.ref, "account_id": target.pk, "cause": "role_change"},
    )
