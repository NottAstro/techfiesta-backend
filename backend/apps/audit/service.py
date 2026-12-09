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

import ipaddress
import logging
import uuid
from collections.abc import Mapping
from typing import Any

from django.conf import settings

from apps.accounts.models import Account, Role
from apps.core.logging import SECRET_KEY_PATTERN

from .actions import REASON_REQUIRED, AuditAction
from .models import ANONYMOUS_ACTOR, SYSTEM_ACTOR, AuditLog

logger = logging.getLogger(__name__)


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
    """The caller's network address (FR-AUD-2 "Source address"; FR-RBAC-15, NFR-SEC-8 per-address limits).

    With `TRUSTED_PROXY_COUNT` = 0 (no proxy) this is REMOTE_ADDR and the forwarding header is ignored.
    With N >= 1 trusted proxies in front, REMOTE_ADDR is the nearest proxy, so the client is the entry N
    positions from the RIGHT of X-Forwarded-For: each trusted proxy appends the address it received the
    request from, so the rightmost N entries are written by infrastructure and everything to the left of
    them is client-controlled and never trusted. A missing or short header, or an entry that is not an IP
    address, falls back to REMOTE_ADDR and logs one warning that never quotes the header (it is
    attacker-controlled).
    """
    remote = _remote_address(request)
    count = getattr(settings, "TRUSTED_PROXY_COUNT", 0)
    if not count:
        return remote
    header = request.META.get("HTTP_X_FORWARDED_FOR", "")
    entries = [part.strip() for part in header.split(",")]
    if not header:
        problem = "is missing or empty"
    elif len(entries) < count:
        problem = "has fewer entries than the configured proxy count"
    elif not entries[-count]:
        problem = "has a blank entry at the trusted position"
    else:
        parsed = _parse_ip(entries[-count])
        if parsed is not None:
            return parsed
        problem = "has an unparsable entry at the trusted position"
    logger.warning(
        "X-Forwarded-For %s with TRUSTED_PROXY_COUNT=%d; falling back to REMOTE_ADDR.", problem, count
    )
    return remote


def _remote_address(request) -> str | None:
    """REMOTE_ADDR as received. An IPv6 zone id (`fe80::1%eth0`) is dropped, because PostgreSQL `inet` refuses
    it and the audit insert would fail."""
    remote = request.META.get("REMOTE_ADDR") or None
    if remote and "%" in remote:
        try:
            ipaddress.IPv6Address(remote.partition("%")[0])
        except ValueError:
            return remote
        return str(ipaddress.IPv6Address(remote.partition("%")[0]))
    return remote


def _normalise_ip(host: str) -> str | None:
    """Canonical text of an IP address: no zone id (refused), IPv4-mapped IPv6 as plain IPv4."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id:
            return None
        if address.ipv4_mapped is not None:
            address = address.ipv4_mapped
    return str(address)


def _parse_ip(entry: str) -> str | None:
    """A normalised IPv4/IPv6 address from a forwarding-header entry, or None.

    A port is removed only where the format is unambiguous: `a.b.c.d:port` or `[v6]:port`; a bare IPv6
    address is never split."""
    host = entry
    if entry.startswith("["):
        inner, bracket, rest = entry[1:].partition("]")
        if not bracket or (rest and not (rest.startswith(":") and rest[1:].isascii() and rest[1:].isdigit())):
            return None
        host = inner
    elif entry.count(":") == 1:
        host, _, port = entry.partition(":")
        if not (port.isascii() and port.isdigit()):
            return None
    return _normalise_ip(host)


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
    subject = original.participant if original.participant_id else None
    return record(
        AuditAction.CORRECTION,
        actor=actor,
        correlation_id=correlation_id,
        # N-9: only a participant subject is copied; a staff-subject original has a null participant.
        participant=subject if subject is not None and subject.role == Role.PARTICIPANT else None,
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
