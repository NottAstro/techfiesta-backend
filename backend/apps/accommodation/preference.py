"""The accommodation preference (ED-27): "Do you require accommodation during the festival?" YES or NO.

One row per account, changeable at any time. It never creates, cancels or changes an application, and NO cannot
be chosen while the participant is on an active application (the section shows the booking instead). YES is
refused when the participant is not eligible (FR-ACM-11); it is accepted while applications are closed (it
records interest only). The settings row is taken first (G11a), so a change serialises with a submission.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.core.errors import ErrorCode
from apps.core.db.retry import retry_on_conflict

from . import locks
from .errors import coded, conflict
from .models import AccommodationPreference, Occupant, Settings
from .types import Preference
from .configuration import is_eligible


def get(account_id: int) -> str | None:
    return AccommodationPreference.objects.filter(pk=account_id).values_list("answer", flat=True).first()


def active_application_exists(account_id: int) -> bool:
    return Occupant.objects.filter(account_id=account_id, released_at__isnull=True).exists()


def set_preference(*, account: Account, answer: str) -> str:
    def attempt() -> str:
        with transaction.atomic():
            locks.lock_accounts([account.pk])  # G1
            locks.lock_settings()  # G11a
            if answer == Preference.NO and active_application_exists(account.pk):
                raise conflict(
                    "answer", "You have an accommodation application; it is shown on your profile instead."
                )
            if answer == Preference.YES and not is_eligible(account, Settings.objects.get(pk=1)):
                raise coded(
                    ErrorCode.ELIGIBILITY_FAILED, "answer", "You are not eligible to apply for accommodation."
                )
            AccommodationPreference.objects.update_or_create(
                account=account, defaults={"answer": answer, "updated_at": Now()}
            )
            return answer

    return retry_on_conflict(attempt)
