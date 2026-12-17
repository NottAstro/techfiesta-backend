"""The email-log side of the purge (SD-91, TD-25, PG-17). No mail is sent by a purge: pending rows of the
account are failed first, then the address is redacted on every row. Template, state and timestamps stay."""

from __future__ import annotations

from django.db.models import Q
from django.db.models.functions import Lower

from .models import EmailLog, EmailState, NotificationPreference

REDACTED = "[purged]"


def _mine(account_id: int, addresses: list[str]):
    mine = Q(account_id=account_id)
    if addresses:
        mine |= Q(account__isnull=True, address__in=addresses)
    return EmailLog.objects.annotate(address=Lower("recipient")).filter(mine)


def has_residue(account_id: int) -> bool:
    return (
        EmailLog.objects.filter(account_id=account_id)
        .filter(~Q(recipient=REDACTED) | (~Q(last_error="") & ~Q(last_error=REDACTED)))
        .exists()
        or EmailLog.objects.filter(account_id=account_id, state=EmailState.PENDING).exists()
        or NotificationPreference.objects.filter(account_id=account_id).exists()
    )


def purge_account(account_id: int, addresses: list[str]) -> dict[str, int]:
    ids = list(_mine(account_id, addresses).select_for_update(of=("self",)).values_list("pk", flat=True))
    rows = EmailLog.objects.filter(pk__in=ids)
    cancelled = rows.filter(state=EmailState.PENDING).update(state=EmailState.FAILED, last_error="purged")
    rows.exclude(last_error="").update(last_error=REDACTED)
    redacted = rows.exclude(recipient=REDACTED).update(recipient=REDACTED)
    preferences = NotificationPreference.objects.filter(account_id=account_id).delete()[0]
    return {"emails_cancelled": cancelled, "emails_redacted": redacted, "preferences": preferences}


def count(account_ids) -> dict[str, int]:
    """For the preview: what would change."""
    return {
        "email_log": EmailLog.objects.filter(account_id__in=account_ids).count(),
        "notification_preference": NotificationPreference.objects.filter(account_id__in=account_ids).count(),
    }
