"""Sign-in identifiers and the Unique User ID (Phase 2 Task 7).

FR-RBAC-14 / FR-TEAM-16: an account is found by college email, SAP ID or Unique User ID. FR-TEAM-17–19 and
TB-53: the Unique User ID is "TF26-" + 8 Crockford base32 characters drawn from `secrets` (40 random bits), so
IDs are neither sequential nor enumerable; it is issued once, on activation, and never changes.
"""

from __future__ import annotations

import re
import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Account

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # no I, L, O, U
UID_PREFIX = "TF26-"
UID_LENGTH = 8
SAP_PATTERN = re.compile(r"^\d{8,12}$")
UID_PATTERN = re.compile(r"^TF26-[0-9A-HJKMNP-TV-Z]{8}$")


def kind_of(identifier: str) -> str:
    """'email', 'sap', 'uid' or 'unknown': decided by the identifier's form alone (never by a lookup)."""
    value = identifier.strip()
    if "@" in value:
        return "email"
    if SAP_PATTERN.fullmatch(value):
        return "sap"
    if UID_PATTERN.fullmatch(value.upper()):
        return "uid"
    return "unknown"


def resolve(identifier: object) -> Account | None:
    """The account an identifier names, or None. Emails match case-insensitively; IDs ignore case."""
    value = str(identifier or "").strip()
    kind = kind_of(value)
    # 4.15b PG-25: a purged account is unknown to every identifier (it keeps its Unique User ID).
    accounts = Account.objects.filter(personal_data_purged_at__isnull=True)
    if kind == "email":
        return accounts.filter(email__iexact=value).first()
    if kind == "sap":
        return accounts.filter(sap_id=value).first()
    if kind == "uid":
        return accounts.filter(unique_user_id=value.upper()).first()
    return None


def new_unique_user_id() -> str:
    return UID_PREFIX + "".join(secrets.choice(CROCKFORD) for _ in range(UID_LENGTH))


def issue_unique_user_id(account: Account) -> str:
    """Give `account` a Unique User ID if it has none (FR-TEAM-17); an existing one never changes
    (FR-TEAM-18).

    Saved immediately, inside the caller's transaction; a collision with another account draws again.
    """
    if account.unique_user_id:
        return account.unique_user_id
    for _ in range(5):
        candidate = new_unique_user_id()
        try:
            with transaction.atomic():
                Account.objects.filter(pk=account.pk, unique_user_id__isnull=True).update(
                    unique_user_id=candidate, updated_at=timezone.now()
                )
        except IntegrityError:
            continue
        account.unique_user_id = candidate
        return candidate
    raise RuntimeError("Could not draw a unique Unique User ID.")
