"""Recording audit events (SRS §3.4; design: docs/design/SECURITY_ARCHITECTURE.md §3.2).

`record()` writes one audit row **inside the caller's transaction**, so an audit record lives and dies with
the business change it describes (FR-LDG-8 pattern). A refused action with no business transaction (a failed
login, a failed OTP) is recorded outside any atomic block and therefore commits on its own.

Credentials never enter an audit record (FR-RBAC-14m, FR-AUD-1): metadata keys that look like a credential are
refused with an error, in every environment, so a mistake fails loudly instead of leaking. Values are not
inspected; callers record IDs and non-personal facts only.

Audit rows are never changed (FR-AUD-3). A correction is a new `audit.correction` row that references the
original (`record_correction`), as §2.2.1 requires: "Corrections are made only by appending compensating
entries".
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from apps.accounts.models import Account, Role
from apps.core.logging import SECRET_KEY_PATTERN

from .actions import REASON_REQUIRED, AuditAction
from .models import ANONYMOUS_ACTOR, SYSTEM_ACTOR, AuditLog


class AuditError(ValueError):
    """An audit record was requested in a form the audit log refuses."""


class _NonAccountActor:
    """An actor that is not an account: a scheduled job (SYSTEM) or an unidentified caller (ANONYMOUS)."""

    __slots__ = ("role",)

    def __init__(self, role: str) -> None:
        self.role = role

    def __repr__(self) -> str:
        return self.role


SYSTEM = _NonAccountActor(SYSTEM_ACTOR)
ANONYMOUS = _NonAccountActor(ANONYMOUS_ACTOR)


def new_correlation_id() -> uuid.UUID:
    """A correlation ID for a new business event; pass it to every record the event produces (FR-AUD-2)."""
    return uuid.uuid4()


def client_address(request) -> str | None:
    """The caller's network address (FR-AUD-2 "Source address"). Proxy headers are configured in Phase 7."""
    return request.META.get("REMOTE_ADDR") or None


def record(
    action: AuditAction | str,
    *,
    actor: Account | _NonAccountActor,
    correlation_id: uuid.UUID,
    participant: Account | None = None,
    target: tuple[str, str] | None = None,
    reason: str = "",
    previous_status: str = "",
    new_status: str = "",
    source_address: str | None = None,
    metadata: Mapping[str, Any] | None = None,
    actor_permission: str = "",
    event_ref: str = "",
    terminal_ref: str = "",
) -> AuditLog:
    """Append one audit record in the current transaction and return it."""
    action = AuditAction(action)  # only catalogued actions (FR-AUD-2 "enumerated action code")
    if not isinstance(correlation_id, uuid.UUID):
        raise AuditError("correlation_id must be a UUID (FR-AUD-2).")
    if action in REASON_REQUIRED and not reason.strip():
        raise AuditError(f"{action} requires a reason (FR-AUD-2).")
    target_type, target_id = target if target is not None else ("", "")
    if bool(target_type) != bool(target_id):
        raise AuditError("A target reference needs both its type and its id.")
    details = {} if metadata is None else dict(metadata)
    _reject_credential_keys(details)
    actor_account, actor_role = _resolve_actor(actor)

    entry = AuditLog.objects.create(
        actor=actor_account,
        actor_role=actor_role,
        actor_permission=actor_permission,
        participant=participant,
        event_ref=event_ref,
        target_type=target_type,
        target_id=target_id,
        terminal_ref=terminal_ref,
        action=action,
        reason=reason,
        previous_status=previous_status,
        new_status=new_status,
        correlation_id=correlation_id,
        source_address=source_address,
        metadata=details,
    )
    entry.refresh_from_db(fields=["created_at", "module"])  # both computed by the database
    return entry


def record_correction(
    original_audit_id: uuid.UUID,
    *,
    actor: Account,
    reason: str,
    correction: Mapping[str, Any],
    correlation_id: uuid.UUID,
) -> AuditLog:
    """Append a compensating `audit.correction` entry for an existing record; the original never changes."""
    if not isinstance(actor, Account) or actor.role != Role.ADMIN:
        raise AuditError("Only an Admin may correct the audit log (§2.2.1).")
    original = AuditLog.objects.filter(audit_id=original_audit_id).first()
    if original is None:
        raise AuditError("There is no audit record with that audit_id.")
    return record(
        AuditAction.CORRECTION,
        actor=actor,
        correlation_id=correlation_id,
        participant=original.participant,
        target=("audit", str(original.audit_id)),
        reason=reason,
        metadata={"correction": dict(correction)},
    )


def _resolve_actor(actor: object) -> tuple[Account | None, str]:
    if isinstance(actor, _NonAccountActor):
        return None, actor.role
    if isinstance(actor, Account) and actor.pk is not None:
        return actor, actor.role
    raise AuditError("An audit record needs an explicit actor: a saved Account, SYSTEM or ANONYMOUS.")


def _reject_credential_keys(value: object, path: str = "metadata") -> None:
    """Refuse credential-like keys anywhere in the metadata. The message names the key, never a value."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise AuditError(f"{path} keys must be strings.")
            where = f"{path}.{key}"
            if SECRET_KEY_PATTERN.search(key):
                raise AuditError(f"{where} looks like a credential and may not be recorded (FR-RBAC-14m).")
            _reject_credential_keys(item, where)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            _reject_credential_keys(item, f"{path}[{index}]")
