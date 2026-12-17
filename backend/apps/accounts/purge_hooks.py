"""The accounts side of the personal-data purge (4.15b PG-1, PG-2, PG-25): the only code that writes a purged
account, and the refusals that stop any later write from bringing a person back.

This module never calls `profile.update_profile`: that would fire the profile-change hooks and raise review
flags (D-10). It never deletes an `Account` row.
"""

from __future__ import annotations

import os
from datetime import datetime

from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError, ErrorCode

from . import storage
from .models import (
    Account,
    AccountSession,
    CredentialSetupToken,
    EmailOtp,
    PasswordResetToken,
    PendingProfileChange,
    ProfileField,
)

ACCOUNT_PURGED = "ACCOUNT_PURGED"
PURGED_MESSAGE = "This account's personal data has been purged."


def purged_email(account_id: int) -> str:
    """Non-deliverable (RFC 2606), unique, and carries the internal id only."""
    return f"purged-{account_id}@purged.invalid"


class AccountPurged(ApiError):
    """409 `VALIDATION_FAILED` with `detail_code` ACCOUNT_PURGED."""

    def __init__(self) -> None:
        super().__init__(
            ErrorCode.VALIDATION_FAILED,
            PURGED_MESSAGE,
            status=409,
            errors={"account": PURGED_MESSAGE},
            extra={"detail_code": ACCOUNT_PURGED},
        )


def is_purged(account_id: int) -> bool:
    """A fresh read: a stale in-memory object cannot pass."""
    return Account.objects.filter(pk=account_id, personal_data_purged_at__isnull=False).exists()


def refuse_if_purged(account: Account) -> None:
    """For an account read AFTER its row lock (or just read): refuse if it is purged."""
    if account.personal_data_purged_at is not None:
        raise AccountPurged


def refuse_if_purged_id(account_id: int) -> None:
    if is_purged(account_id):
        raise AccountPurged


def known_addresses(account: Account) -> list[str]:
    """The addresses this account is known by, lower-cased; read before the pending changes are deleted."""
    pending = PendingProfileChange.objects.filter(account_id=account.pk, field=ProfileField.EMAIL)
    values = [account.email, *pending.values_list("new_value", flat=True)]
    return sorted({value.lower() for value in values if value and not value.endswith("@purged.invalid")})


def delete_derived_rows(account_id: int) -> dict[str, int]:
    """G2 order (plan 8.1): pending changes, codes, links, sessions. The caller holds the account lock."""
    list(PendingProfileChange.objects.select_for_update().filter(account_id=account_id).values_list("pk"))
    counts = {
        "pending_changes": PendingProfileChange.objects.filter(account_id=account_id).delete()[0],
        "verification_codes": EmailOtp.objects.filter(account_id=account_id).delete()[0],
        "setup_links": CredentialSetupToken.objects.filter(account_id=account_id).delete()[0],
        "reset_links": PasswordResetToken.objects.filter(account_id=account_id).delete()[0],
        "sessions": AccountSession.objects.filter(account_id=account_id).delete()[0],
    }
    return counts


def pseudonymise(account_id: int, *, now: datetime) -> None:
    """Clear every personal column in place and set the set-once marker (plan 3.1)."""
    from .passwords import destroy_password  # passwords imports the mail service, which imports this module

    destroy_password(account_id)  # first: the shape CHECK and the freeze need it before the marker is set
    Account.objects.filter(pk=account_id, personal_data_purged_at__isnull=True).update(
        full_name="",
        email=purged_email(account_id),
        sap_id=None,
        mobile="",
        institution_name="",
        city="",
        programme="",
        year_of_study="",
        campus=None,
        campus_other="",
        id_document_ref="",
        approval_reason="",
        personal_data_purged_at=now,
        updated_at=now,
    )


def has_residue(account_id: int) -> bool:
    """Rows about a purged account that a later request could have created."""
    models = (PendingProfileChange, EmailOtp, CredentialSetupToken, PasswordResetToken, AccountSession)
    return any(model.objects.filter(account_id=account_id).exists() for model in models)


def unrecognised_document_holders(account_ids) -> set[int]:
    """Accounts with a current or earlier (reapplication) ID-document name the system did not generate."""
    ids = list(Account.objects.filter(pk__in=account_ids).values_list("pk", flat=True))
    named = list(
        Account.objects.filter(pk__in=ids).exclude(id_document_ref="").values_list("pk", "id_document_ref")
    )
    earlier = AuditLog.objects.filter(
        target_type="account",
        target_id__in=[str(pk) for pk in ids],
        action=AuditAction.APPROVAL_REQUESTED,
    ).values_list("target_id", "metadata")
    for target, metadata in earlier.iterator():
        previous = metadata.get("previous_document") if isinstance(metadata, dict) else None
        if isinstance(previous, str) and previous:
            named.append((int(target), previous))
    return {pk for pk, name in named if not storage.is_generated_name(name)}


def id_document_orphans(*, older_than: datetime) -> list[str]:
    """Generated ID-document files nothing refers to (a crashed sign-up), older than `older_than`. A name any
    account refers to, now or in an earlier reapplication of an unpurged account, is kept."""
    root = storage.private_storage().path(storage.ID_DOCUMENT_DIR)
    if not os.path.isdir(root):
        return []
    with os.scandir(root) as entries:
        found = [
            name
            for e in entries
            if storage.is_generated_name(name := f"{storage.ID_DOCUMENT_DIR}/{e.name}")
            and e.is_file(follow_symlinks=False)
            and e.stat().st_mtime < older_than.timestamp()
        ]
    referenced = set(Account.objects.exclude(id_document_ref="").values_list("id_document_ref", flat=True))
    unpurged = {
        str(pk)
        for pk in Account.objects.filter(personal_data_purged_at__isnull=True).values_list("pk", flat=True)
    }
    earlier = AuditLog.objects.filter(target_type="account", action=AuditAction.APPROVAL_REQUESTED)
    for target_id, metadata in earlier.values_list("target_id", "metadata").iterator():
        previous = metadata.get("previous_document") if isinstance(metadata, dict) else None
        if target_id in unpurged and previous:
            referenced.add(previous)
    return sorted(set(found) - referenced)
