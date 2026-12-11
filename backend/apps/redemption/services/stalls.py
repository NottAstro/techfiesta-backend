"""Stalls: create, edit, suspend and reinstate, rotate the QR (4.12a plan sections 3, 5.3, 6, 10; RD-2, RD-3;
FR-RDM-3, 4, 6, 10). Admin only (`MANAGE_VENDORS`); the view admits the capability and the actor is re-read
here
as stored now (AUD-30).

Locks: the acting account `FOR SHARE` (and, on create, the target account, ascending); then the stall `FOR NO
KEY
UPDATE`, or `FOR UPDATE` for a rotation (the QR token is a unique column, so the UPDATE is a key update, R2).
None of these takes G3: an Admin stall operation never moves coins.
"""

from __future__ import annotations

import uuid

from django.db import IntegrityError, connection, transaction
from django.db.models.functions import Now

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import validation as v
from apps.ledger import clock, engine, keys
from apps.ledger.engine import constraint_of

from .. import locks, tokens
from ..constants import REF_PATTERNS
from ..errors import conflict, invalid, not_found
from ..models import Allocation, Vendor

ADMINS = frozenset({Role.ADMIN})


def lock_accounts_share(*ids: int) -> None:
    """The accounts `FOR SHARE`, ascending (G1); a missing row is simply not locked."""
    if not connection.in_atomic_block:
        raise RuntimeError("The account locks must be taken inside a transaction.")
    with connection.cursor() as cursor:
        for pk in sorted(set(ids)):
            cursor.execute("SELECT id FROM accounts_account WHERE id = %s FOR SHARE", [pk])


def clean_ref(raw: object, kind: str, field: str = "ref") -> str:
    if not isinstance(raw, str) or not REF_PATTERNS[kind].fullmatch(raw):
        raise not_found(f"There is no such {kind}.", field if field != "ref" else "")
    return raw


def _version(raw: object) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1 or raw > 2_000_000_000:
        raise invalid("version", "Send the version you last read.")
    return raw


def vendor_json(vendor: Vendor, account: Account, item_count: int) -> dict:
    return {
        "ref": vendor.ref,
        "stall_name": vendor.stall_name,
        "location": vendor.location,
        "operating_hours": vendor.operating_hours,
        "state": vendor.state,
        "account": {"id": account.pk, "full_name": account.full_name, "state": account.state},
        "item_count": item_count,
        "qr_rotated_at": vendor.qr_rotated_at.isoformat(),
        "version": vendor.version,
    }


def vendor_view(vendor: Vendor) -> dict:
    account = Account.objects.get(pk=vendor.account_id)
    count = Allocation.objects.filter(
        vendor_id=vendor.pk, active=True, item__archived_at__isnull=True
    ).count()
    return vendor_json(vendor, account, count)


def _fields(data: dict, *, creating: bool) -> dict:
    problems = v.Problems()
    values: dict = {}
    if creating or "stall_name" in data:
        values["stall_name"] = problems.run(v.text, "stall_name", data.get("stall_name"), max_length=120)
    for name in ("location", "operating_hours"):
        if name in data or creating:
            values[name] = problems.run(v.optional_text, name, data.get(name, ""), max_length=200)
    problems.check()
    return values


def create_vendor(*, actor_id: int, data: dict, correlation_id: uuid.UUID) -> Vendor:
    """FR-RDM-3: one stall per VENDOR account. 409 `errors.account_id` for a wrong or taken account."""
    account_id = data.get("account_id")
    if isinstance(account_id, bool) or not isinstance(account_id, int) or not 1 <= account_id <= 2**62:
        raise invalid("account_id", "Send the id of a Vendor account.")
    values = _fields(data, creating=True)
    return engine.run(lambda: _create(actor_id, account_id, values, correlation_id))


def _create(actor_id: int, account_id: int, values: dict, correlation_id: uuid.UUID) -> Vendor:
    with transaction.atomic():
        lock_accounts_share(actor_id, account_id)
        actor = current_actor(actor_id, roles=ADMINS)
        account = Account.objects.filter(pk=account_id).first()
        if account is None:
            raise not_found("There is no such account.", "account_id")
        if account.role != Role.VENDOR:
            raise conflict("account_id", "That account is not a Vendor account.")
        if Vendor.objects.filter(account_id=account_id).exists():
            raise conflict("account_id", "That account already has a stall.")
        try:
            with transaction.atomic():
                vendor = Vendor.objects.create(
                    ref=keys.new_ref("VN-"),
                    account_id=account_id,
                    stall_name=values["stall_name"],
                    location=values["location"],
                    operating_hours=values["operating_hours"],
                    state="ACTIVE",
                    qr_token=tokens.new_qr_token(),
                    qr_rotated_at=clock.posting_instant(),
                    version=1,
                )
        except IntegrityError as exc:
            if constraint_of(exc) == "redemption_vendor_account_key":  # M-5: the winner of a race
                raise conflict("account_id", "That account already has a stall.") from exc
            raise
        audit.record(
            AuditAction.REDEMPTION_VENDOR_CREATED,
            actor=actor,
            correlation_id=correlation_id,
            target=("vendor", vendor.ref),
            new_status=vendor.state,
            metadata={
                "stall_name": vendor.stall_name,
                "location": vendor.location,
                "operating_hours": vendor.operating_hours,
                "account_id": account_id,
            },
        )
        return vendor


def _locked_vendor(ref: str, *, mode: str) -> Vendor:
    row = Vendor.objects.filter(ref=ref).values_list("pk", flat=True).first()
    if row is None or not locks.lock_vendor(row, mode):
        raise not_found("There is no such stall.")
    return Vendor.objects.get(pk=row)


def update_vendor(*, actor_id: int, ref: str, data: dict, correlation_id: uuid.UUID) -> Vendor:
    ref = clean_ref(ref, "vendor")
    version = _version(data.get("version"))
    values = _fields(data, creating=False)
    if not values:
        raise invalid("stall_name", "Nothing to change.")
    return engine.run(lambda: _update(actor_id, ref, version, values, correlation_id))


def _update(actor_id, ref, version, values, correlation_id) -> Vendor:
    with transaction.atomic():
        lock_accounts_share(actor_id)
        actor = current_actor(actor_id, roles=ADMINS)
        vendor = _locked_vendor(ref, mode=locks.NO_KEY_UPDATE)
        if vendor.version != version:
            raise conflict("version", "This stall was changed by someone else. Reload and try again.")
        changes = {
            k: {"before": getattr(vendor, k), "after": x}
            for k, x in values.items()
            if getattr(vendor, k) != x
        }
        if not changes:
            raise conflict("stall_name", "The request changes nothing.")
        Vendor.objects.filter(pk=vendor.pk).update(  # explicit columns: never `**` (TD-49 (a))
            stall_name=values.get("stall_name", vendor.stall_name),
            location=values.get("location", vendor.location),
            operating_hours=values.get("operating_hours", vendor.operating_hours),
            version=vendor.version + 1,
            updated_at=Now(),
        )
        audit.record(
            AuditAction.REDEMPTION_VENDOR_CHANGED,
            actor=actor,
            correlation_id=correlation_id,
            target=("vendor", vendor.ref),
            new_status=vendor.state,
            metadata={"changes": changes},
        )
        return Vendor.objects.get(pk=vendor.pk)


def set_state(*, actor_id: int, ref: str, state: object, reason: object, correlation_id: uuid.UUID) -> Vendor:
    """Suspend or reinstate a stall (FR-RDM-6); a reason is required (RD-19)."""
    ref = clean_ref(ref, "vendor")
    if state not in ("ACTIVE", "SUSPENDED"):
        raise invalid("state", "Must be ACTIVE or SUSPENDED.")
    text = v.reason(reason, required=True)
    return engine.run(lambda: _set_state(actor_id, ref, state, text, correlation_id))


def _set_state(actor_id, ref, state, reason, correlation_id) -> Vendor:
    with transaction.atomic():
        lock_accounts_share(actor_id)
        actor = current_actor(actor_id, roles=ADMINS)
        vendor = _locked_vendor(ref, mode=locks.NO_KEY_UPDATE)
        if vendor.state == state:
            raise conflict("state", f"The stall is already {state.lower()}.")
        Vendor.objects.filter(pk=vendor.pk).update(state=state, version=vendor.version + 1, updated_at=Now())
        audit.record(
            AuditAction.REDEMPTION_VENDOR_SUSPENDED
            if state == "SUSPENDED"
            else AuditAction.REDEMPTION_VENDOR_REINSTATED,
            actor=actor,
            correlation_id=correlation_id,
            target=("vendor", vendor.ref),
            reason=reason,
            previous_status=vendor.state,
            new_status=state,
            metadata={"qr_rotated_at": vendor.qr_rotated_at.isoformat()},
        )
        return Vendor.objects.get(pk=vendor.pk)


def rotate_qr(*, actor_id: int, ref: str, reason: object, correlation_id: uuid.UUID) -> Vendor:
    """Replace the stall's QR token (FR-RDM-10): the old payload answers 404 from the commit on."""
    ref = clean_ref(ref, "vendor")
    text = v.reason(reason, required=True)
    return engine.run(lambda: _rotate(actor_id, ref, text, correlation_id))


def _rotate(actor_id, ref, reason, correlation_id) -> Vendor:
    with transaction.atomic():
        lock_accounts_share(actor_id)
        actor = current_actor(actor_id, roles=ADMINS)
        vendor = _locked_vendor(ref, mode=locks.UPDATE)  # a key update: FOR UPDATE (R2)
        rotated = clock.posting_instant()
        Vendor.objects.filter(pk=vendor.pk).update(
            qr_token=tokens.new_qr_token(),
            qr_rotated_at=rotated,
            version=vendor.version + 1,
            updated_at=Now(),
        )
        audit.record(
            AuditAction.REDEMPTION_QR_ROTATED,
            actor=actor,
            correlation_id=correlation_id,
            target=("vendor", vendor.ref),
            reason=reason,
            new_status=vendor.state,
            metadata={"qr_rotated_at": rotated.isoformat()},
        )
        return Vendor.objects.get(pk=vendor.pk)
