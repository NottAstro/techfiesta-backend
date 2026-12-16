"""The accounts side of the personal-data purge (4.15b PG-1, PG-2, PG-25): the only code that writes a purged
account, and the refusals that stop any later write from bringing a person back.

This module never calls `profile.update_profile`: that would fire the profile-change hooks and raise review
flags (D-10). It never deletes an `Account` row.
"""

from __future__ import annotations

from datetime import datetime

from apps.core.errors import ApiError, ErrorCode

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
