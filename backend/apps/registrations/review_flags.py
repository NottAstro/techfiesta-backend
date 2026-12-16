"""FR-TEAM-51 (4.6c2): Eligibility review flags on confirmed registrations after a participant profile
edit (year, campus or programme).

An eligible registration stays CONFIRMED and retains its QR code and Base Coins; instead, an append-only
`RegistrationReviewFlag` is raised inside the profile update transaction (`accounts.hooks`) and listed for
Admin review. Resolving a flag requires a non-empty reason (`reason`, 1..500 chars) and never changes the
registration itself.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError, ErrorCode
from apps.events import eligibility, validation

from . import evaluate, locks, refs
from .models import Registration, RegistrationReviewFlag
from .types import CONFIRMED_STATES, RegistrationState

MAX_REASON = 500
ELIGIBILITY_PROFILE_FIELDS = frozenset({"year", "campus", "program"})
FLAG_STATES = frozenset({"OPEN", "RESOLVED"})
NOT_FOUND = "There is no such record."
NOT_ADMIN = "Only an active Admin may resolve review flags."


@dataclass(frozen=True)
class ResolveOutcome:
    flag: RegistrationReviewFlag
    replayed: bool


def parse_flag_state(raw: str | None) -> str | None:
    if raw is None or raw == "":
        return None
    if "\x00" in raw or raw not in FLAG_STATES:
        raise validation.field_error("state", "Must be OPEN or RESOLVED.")
    return raw


def _parse_reason(data: Any) -> str:
    if not isinstance(data, dict):
        raise validation.invalid({}, "The request body must be a JSON object.")
    validation.reject_unknown(data, frozenset({"reason"}))
    if "reason" not in data:
        raise validation.field_error("reason", "This field is required.")
    problems = validation.Problems()
    reason = problems.run(validation.text, "reason", data["reason"], max_length=MAX_REASON)
    problems.check()
    return str(reason)


def on_profile_changed(
    *,
    account: Account,
    changed_fields: list[str],
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> None:
    """`accounts.hooks` target: re-judge each CONFIRMED registration after year/campus/programme edits."""
    if account.role != Role.PARTICIPANT or account.state != AccountState.ACTIVE:
        return
    relevant = [field for field in changed_fields if field in ELIGIBILITY_PROFILE_FIELDS]
    if not relevant:
        return
    confirmed = list(
        Registration.objects.filter(participant_id=account.pk, state=RegistrationState.CONFIRMED.value)
        .select_related("event")
        .order_by("id")
    )
    if not confirmed:
        return
    confirmed_event_ids = set(
        Registration.objects.filter(participant_id=account.pk, state__in=CONFIRMED_STATES).values_list(
            "event_id", flat=True
        )
    )
    open_reg_ids = set(
        RegistrationReviewFlag.objects.filter(
            registration_id__in=[r.pk for r in confirmed], state="OPEN"
        ).values_list("registration_id", flat=True)
    )
    now = timezone.now()
    for reg in confirmed:
        if reg.pk in open_reg_ids:
            continue
        failures = eligibility.evaluate(
            reg.event,
            account,
            confirmed_event_ids=confirmed_event_ids,
            describe_prior=evaluate.visible_only,
        )
        if not failures:
            continue
        flag = _create_flag(
            registration=reg,
            account=account,
            changed_fields=relevant,
            failures=failures,
            now=now,
        )
        if flag is None:
            continue
        open_reg_ids.add(reg.pk)
        audit.record(
            AuditAction.REGISTRATION_REVIEW_FLAGGED,
            actor=account,
            correlation_id=correlation_id,
            participant=account,
            target=("review_flag", flag.ref),
            event_ref=reg.event.ref,
            new_status="OPEN",
            source_address=source_address,
            metadata={
                "registration": reg.ref,
                "fields": relevant,
                "constraints": [f.constraint for f in failures],
            },
        )


def _create_flag(
    *,
    registration: Registration,
    account: Account,
    changed_fields: list[str],
    failures: list[eligibility.Failure],
    now,
) -> RegistrationReviewFlag | None:
    payload = [{"constraint": f.constraint, "field": f.field, "message": f.message} for f in failures]
    for _ in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return RegistrationReviewFlag.objects.create(
                    ref=refs.new_review_flag_ref(),
                    registration=registration,
                    event=registration.event,
                    participant=account,
                    changed_fields=list(changed_fields),
                    reasons=payload,
                    state="OPEN",
                    created_at=now,
                )
        except IntegrityError as exc:
            cname = constraint_name(exc)
            if cname == "registrations_reviewflag_one_open":
                return None
            if cname != "registrations_reviewflag_ref_key":
                raise
    raise RuntimeError("A review flag reference could not be drawn.")


def list_flags(*, state: str | None = None):
    rows = RegistrationReviewFlag.objects.select_related(
        "registration", "event", "participant", "resolved_by"
    ).order_by("-created_at", "-id")
    if state is not None:
        rows = rows.filter(state=state)
    return rows


def resolve_flag(
    flag_ref: str,
    data: Any,
    *,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ResolveOutcome:
    if not refs.REVIEW_FLAG_PATTERN.fullmatch(flag_ref):
        raise ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)
    reason = _parse_reason(data)
    return retry_on_conflict(
        lambda: _resolve(
            flag_ref=flag_ref,
            reason=reason,
            actor_id=actor.pk,
            correlation_id=correlation_id,
            source_address=source_address,
        )
    )


def _resolve(
    *,
    flag_ref: str,
    reason: str,
    actor_id: int,
    correlation_id: uuid.UUID,
    source_address: str | None,
) -> ResolveOutcome:
    with transaction.atomic():
        locks.lock_accounts({actor_id})
        admin = Account.objects.filter(pk=actor_id).first()
        if (
            admin is None
            or admin.role != Role.ADMIN
            or admin.state != AccountState.ACTIVE
            or admin.security_state != SecurityState.NONE
        ):
            raise ApiError(ErrorCode.FORBIDDEN, NOT_ADMIN, status=403)
        flag = (
            RegistrationReviewFlag.objects.select_for_update(of=("self",))
            .select_related("registration", "event", "participant", "resolved_by")
            .filter(ref=flag_ref)
            .first()
        )
        if flag is None:
            raise ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)
        if flag.state == "RESOLVED":
            return ResolveOutcome(flag=flag, replayed=True)
        instant = timezone.now()
        updated = RegistrationReviewFlag.objects.filter(pk=flag.pk, state="OPEN").update(
            state="RESOLVED",
            resolved_at=instant,
            resolved_by_id=admin.pk,
            resolution_reason=reason,
        )
        if updated != 1:
            raise ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)
        flag = RegistrationReviewFlag.objects.select_related(
            "registration", "event", "participant", "resolved_by"
        ).get(pk=flag.pk)
        audit.record(
            AuditAction.REGISTRATION_REVIEW_FLAG_RESOLVED,
            actor=admin,
            correlation_id=correlation_id,
            participant=flag.participant,
            target=("review_flag", flag.ref),
            event_ref=flag.event.ref,
            reason=reason,
            previous_status="OPEN",
            new_status="RESOLVED",
            source_address=source_address,
            metadata={"registration": flag.registration.ref},
        )
        return ResolveOutcome(flag=flag, replayed=False)
