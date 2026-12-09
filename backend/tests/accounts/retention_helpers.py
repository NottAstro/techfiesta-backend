"""TEST-ONLY helpers for the 4.15a retention tests (SD-90, SD-92; plan 4.15a)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts import storage
from apps.accounts.identifiers import new_unique_user_id
from apps.accounts.models import (
    Account,
    AccountState,
    ParticipantType,
    PendingProfileChange,
    ProfileField,
    Role,
)
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog

PASSWORD = "correct horse battery staple"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
DAY = timedelta(days=1)
SECOND = timedelta(seconds=1)
# A fixed "now" for the job under test; every age in the tests is relative to it.
NOW = timezone.now().replace(microsecond=0)


def stored_file(content: bytes = PNG) -> str:
    """Store a real file through the production storage and return its generated name."""
    return storage.store_id_document(SimpleUploadedFile("card.png", content, content_type="image/png"), "png")


def file_exists(name: str) -> bool:
    return storage.private_storage().exists(name)


def make_account(
    state: str = AccountState.ACTIVE,
    *,
    participant_type: str = ParticipantType.EXTERNAL,
    ref: str | None = "",
    email: str | None = None,
) -> Account:
    """A participant account in `state`. `ref` is the ID-document reference ("" for none)."""
    active = state in (AccountState.ACTIVE, AccountState.SUSPENDED)
    return Account.objects.create_account(
        email or f"ret-{uuid.uuid4().hex[:10]}@example.com",
        password=PASSWORD,
        full_name="Retention Test",
        role=Role.PARTICIPANT,
        participant_type=participant_type,
        state=state,
        id_document_ref=ref or "",
        unique_user_id=new_unique_user_id() if active else None,
    )


def decision_row(
    account: Account, at: datetime, action: AuditAction = AuditAction.APPROVED, **metadata
) -> AuditLog:
    """An `identity.approved` / `identity.rejected` audit row for the account, stamped `at` (test setup)."""
    return AuditLog.objects.create(
        actor=None,
        actor_role="SYSTEM",
        participant=account,
        target_type="account",
        target_id=str(account.pk),
        action=action,
        reason="Checked the ID card",
        correlation_id=uuid.uuid4(),
        created_at=at,
        metadata=metadata,
    )


def reapplication_row(account: Account, previous_document: str, at: datetime | None = None) -> AuditLog:
    """An `identity.approval_requested` row, as `approval._reapply` writes it."""
    return AuditLog.objects.create(
        actor=account,
        actor_role=account.role,
        participant=account,
        target_type="account",
        target_id=str(account.pk),
        action=AuditAction.APPROVAL_REQUESTED,
        correlation_id=uuid.uuid4(),
        created_at=at or NOW - timedelta(days=200),
        metadata={"reapplication": True, "previous_document": previous_document},
    )


def decided_account(
    state: str = AccountState.ACTIVE,
    *,
    age: timedelta = timedelta(days=89),
    ref: str | None = None,
    action: AuditAction | None = None,
) -> Account:
    """An external account with a real stored file and a decision `age` before `NOW`."""
    name = ref if ref is not None else stored_file()
    person = make_account(state, ref=name)
    if action is None:
        action = AuditAction.REJECTED if state == AccountState.REJECTED else AuditAction.APPROVED
    decision_row(person, NOW - age, action)
    return person


def pending(
    account: Account,
    age: timedelta,
    *,
    field: str = ProfileField.EMAIL,
    value: str | None = None,
    consumed: bool = False,
) -> PendingProfileChange:
    """A pending change created `age` before `NOW`."""
    row = PendingProfileChange.objects.create(
        account=account,
        field=field,
        new_value=value or f"new-{uuid.uuid4().hex[:8]}@example.com",
        consumed_at=NOW if consumed else None,
    )
    PendingProfileChange.objects.filter(pk=row.pk).update(created_at=NOW - age)
    return row


def audits(account: Account, action: AuditAction) -> list[AuditLog]:
    return list(
        AuditLog.objects.filter(target_type="account", target_id=str(account.pk), action=action).order_by(
            "id"
        )
    )


def everything(row: AuditLog) -> str:
    """Every column of an audit row and its metadata JSON, as one string."""
    columns = [getattr(row, f.attname) for f in AuditLog._meta.concrete_fields if f.attname != "metadata"]
    return json.dumps(row.metadata, sort_keys=True) + " " + " ".join(str(c) for c in columns)
