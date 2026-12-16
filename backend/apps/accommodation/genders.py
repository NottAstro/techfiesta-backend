"""The gender option list and the recorded genders (AC-3, AC-4; FR-ACM-6 to 9; ED-C5, ED-32).

* The option list is Admin-maintained and restricted: `code` never changes, an option is never deleted,
nothing
  is seeded (the values are the owner's). Tests use test-only codes (SD-13).
* A person's gender is restricted data (FR-ACM-9): it never enters an audit row, a log line, an email, a URL
or
  a participant response. Audit metadata carries the `source` only.
* ED-32: only a person's OWN declaration is written to their profile (`ParticipantGender`, source SELF); what
an
  applicant declares for someone else lives only on that application's occupant row. An Admin may correct a
  recorded gender with a reason (source ADMIN), and only while the person is on no active application.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models.functions import Now
from django.utils import timezone

from apps.accounts import purge_hooks
from apps.accounts.models import Account, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.festival.registry import ValueProblems, clean_text

from . import locks
from .configuration import _constraint
from .errors import conflict, invalid, invalid_many, not_found
from .models import GenderOption, Occupant, ParticipantGender, Settings
from .types import MAX_OPTIONS, GenderSource

OPTION_FIELDS = frozenset({"label", "display_order", "active"})


def _option_payload(option: GenderOption) -> dict[str, Any]:
    return {
        "code": option.code,
        "label": option.label,
        "display_order": option.display_order,
        "active": option.active,
        "version": option.version,
    }


option_payload = _option_payload


def parse_label(raw: Any) -> str:
    try:
        return clean_text("label", raw, max_length=60)
    except ValueProblems as problem:
        raise invalid_many(problem.errors) from None


def parse_order(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= 1000:
        raise invalid("display_order", "Must be a whole number from 0 to 1000.")
    return raw


def create_option(
    *, actor: Account, code: str, label: str, display_order: int, correlation_id: uuid.UUID
) -> GenderOption:
    def attempt() -> GenderOption:
        with transaction.atomic():
            locks.lock_accounts([], actor_id=actor.pk)
            locks.lock_settings()  # G11a
            if GenderOption.objects.count() >= MAX_OPTIONS:
                raise conflict("code", f"At most {MAX_OPTIONS} gender options.")
            try:
                with transaction.atomic():
                    option = GenderOption.objects.create(
                        code=code, label=label, display_order=display_order, active=True, version=1
                    )
            except IntegrityError as exc:
                if "accommodation_genderoption_pkey" in str(exc) or _constraint(exc).endswith("_pkey"):
                    raise conflict("code", "A gender option with this code already exists.") from exc
                raise
            audit.record(
                AuditAction.ACCOMMODATION_GENDER_OPTION_CREATED,
                actor=actor,
                correlation_id=correlation_id,
                target=("gender_option", code),
                metadata={"after": {"label": label, "display_order": display_order, "active": True}},
            )
            return option

    return retry_on_conflict(attempt)


def change_option(
    *, actor: Account, code: str, changes: Mapping[str, Any], version: int, correlation_id: uuid.UUID
) -> GenderOption:
    def attempt() -> GenderOption:
        with transaction.atomic():
            locks.lock_accounts([], actor_id=actor.pk)
            locks.lock_settings()  # G11a, then the option row
            if not locks.lock_option(code):
                raise not_found("There is no such gender option.")
            option = GenderOption.objects.get(pk=code)
            if option.version != version:
                raise conflict("version", "The option changed since you loaded it. Reload and try again.")
            actual = {n: v for n, v in changes.items() if getattr(option, n) != v}
            if not actual:
                raise invalid("changes", "The request changes nothing.")
            if actual.get("active") is False and Settings.objects.get(pk=1).intake_mode == "BOOKING":
                if not GenderOption.objects.filter(active=True).exclude(pk=code).exists():
                    raise conflict("active", "The last active gender option stays while BOOKING is open.")
            before = {n: getattr(option, n) for n in actual}
            try:
                with transaction.atomic():
                    GenderOption.objects.filter(pk=code).update(
                        **actual, version=option.version + 1, updated_at=Now()
                    )
            except IntegrityError as exc:
                if _constraint(exc) == "accommodation_open_needs_gender":
                    raise conflict("active", "The last active gender option stays while open.") from exc
                raise
            audit.record(
                AuditAction.ACCOMMODATION_GENDER_OPTION_CHANGED,
                actor=actor,
                correlation_id=correlation_id,
                target=("gender_option", code),
                metadata={"before": before, "after": dict(actual)},
            )
            return GenderOption.objects.get(pk=code)

    return retry_on_conflict(attempt)


def options() -> list[GenderOption]:
    return list(GenderOption.objects.order_by("display_order", "code"))


def recorded_gender(account_id: int) -> str | None:
    row = ParticipantGender.objects.filter(pk=account_id).values_list("gender_id", flat=True).first()
    return row


def record_own(*, account: Account, code: str) -> None:
    """The applicant's own declaration goes to their profile when they have none (FR-ACM-8, ED-32). Never
    overwrites a recorded value. The caller holds G1 and G11a."""
    if not ParticipantGender.objects.filter(pk=account.pk).exists():
        ParticipantGender.objects.create(
            account=account, gender_id=code, source=GenderSource.SELF, set_by=account, set_at=timezone.now()
        )


def correct_gender(
    *, actor: Account, account_id: int, gender: str, reason: str, correlation_id: uuid.UUID
) -> None:
    """Admin correction of a recorded gender (ED-32, FR-ACM-9): a reason, an audit row without the value, and
    only while the person is on no active application."""

    def attempt() -> None:
        with transaction.atomic():
            locks.lock_accounts([account_id], actor_id=actor.pk)  # G1
            locks.lock_settings()  # G11a
            target = Account.objects.filter(pk=account_id, role=Role.PARTICIPANT).first()
            if target is None:
                raise not_found("There is no such participant.")
            purge_hooks.refuse_if_purged(target)  # 4.15b D-11
            option = GenderOption.objects.filter(pk=gender, active=True).first()
            if option is None:
                raise invalid("gender", "Choose one of the active gender options.")
            if Occupant.objects.filter(account_id=account_id, released_at__isnull=True).exists():
                raise conflict("state", "This person is on an active application; it cannot be changed now.")
            changed = ParticipantGender.objects.filter(account=target).update(
                gender=option, source=GenderSource.ADMIN, set_by=actor, set_at=timezone.now()
            )
            if not changed:
                ParticipantGender.objects.create(
                    account=target,
                    gender=option,
                    source=GenderSource.ADMIN,
                    set_by=actor,
                    set_at=timezone.now(),
                )
            audit.record(
                AuditAction.ACCOMMODATION_GENDER_CORRECTED,
                actor=actor,
                correlation_id=correlation_id,
                participant=target,
                target=("accommodation_gender", str(target.pk)),
                reason=reason,
                metadata={"source": GenderSource.ADMIN.value},
            )

    retry_on_conflict(attempt)
