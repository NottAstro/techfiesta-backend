"""Who may take part, and the FR-SQ-14 card (plan A.3, A.9 SQ-8).

Eligibility (FR-SQ-2, 16): a `CONFIRMED` (or `CHECKED_IN`) registration for the activity's SideQuest
event, and an `ACTIVE` account with no security restriction. The registration is judged FIRST, so an
identifier that names no participant, a staff account, or a participant with no confirmed registration
(suspended or not) all answer the same `NOT_REGISTERED`, with no name or identifier: the lab desk cannot
be used to turn SAP IDs into names (SQ-8). A registered participant who is suspended or restricted is
refused `ELIGIBILITY_FAILED` with `reason` `ACCOUNT_NOT_ACTIVE` (never the `ACCOUNT_NOT_ACTIVE` code: the
portal signs the CALLER out on that code).
"""

from __future__ import annotations

from datetime import datetime

from apps.accounts import purge_hooks
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.core.errors import ApiError
from apps.registrations.models import Registration

from . import errors, limits
from .models import Attempt, AttemptState, DifficultyTier, ExternalHandle, QuestActivity

CONFIRMED_STATES = ("CONFIRMED", "CHECKED_IN")
KEY_TYPES = ("sap_id", "unique_user_id", "qr")


class Refuse(Exception):
    """A refusal that is audited and answered after the transaction commits (a raise inside the block would
    roll the audit row back). `code` is the plan's own name; it is also the audit `refusal` value."""

    def __init__(self, error: ApiError) -> None:
        super().__init__(error.message)
        self.error = error
        self.code = (error.extra or {}).get("reason") or str(error.code)


def participant_id_by_key(key_type: str, value: str) -> int | None:
    """A plain read, before any lock: the participant account's id (immutable) for one identifier."""
    found = (
        Account.objects.filter(**{key_type: value}, role=Role.PARTICIPANT)
        .values_list("pk", "personal_data_purged_at")
        .first()
    )
    if found is not None and found[1] is not None:
        raise purge_hooks.AccountPurged  # 4.15b D-11
    return found[0] if found else None


def registration_for(event_id: int, participant_id: int) -> Registration | None:
    return (
        Registration.objects.filter(
            event_id=event_id, participant_id=participant_id, state__in=CONFIRMED_STATES
        )
        .order_by("-id")
        .first()
    )


def locked_registration(registration_id: int) -> Registration | None:
    """The registration a check-in names, re-read after the caller locked its row: None unless it is still
    `CONFIRMED` or `CHECKED_IN` (a cancellation committed before the lock is seen here)."""
    return Registration.objects.filter(pk=registration_id, state__in=CONFIRMED_STATES).first()


def judge(participant: Account | None, registration: Registration | None) -> None:
    """Raise `Refuse` unless this participant may take part (see the module docstring for the order)."""
    if participant is None or registration is None:
        raise Refuse(errors.not_registered())
    if participant.state != AccountState.ACTIVE or participant.security_state != SecurityState.NONE:
        raise Refuse(errors.not_active())


def evaluate_tiers(
    participant_id: int, activity: QuestActivity, tiers: list[DifficultyTier], day: int
) -> list[tuple[DifficultyTier, limits.Evaluation]]:
    """Informational limit state per tier (no lock; the start re-checks under the participant lock)."""
    base = limits.build_context(participant_id=participant_id, activity=activity, tier=None, day=day)
    return [(tier, limits.evaluate(base.for_tier(tier))) for tier in tiers]


def card(
    participant: Account,
    registration: Registration,
    activity: QuestActivity,
    *,
    day: int | None,
    lab_open: bool,
    now: datetime,  # noqa: ARG001  (kept for the 4.8e staff-verification card)
) -> dict:
    """The FR-SQ-14 card of a participant who has a confirmed registration. Never medical, accessibility,
    gender or emergency-contact data (ED-C16 item 8)."""
    tiers = list(DifficultyTier.objects.filter(activity_id=activity.pk, active=True).order_by("sort", "id"))
    rows = []
    used_today = 0
    extra = 0
    best: int | None = None
    binding: str | None = None
    if day is not None and tiers:
        evaluations = evaluate_tiers(participant.pk, activity, tiers, day)
        attempted = set(
            Attempt.objects.filter(participant_id=participant.pk, activity_id=activity.pk, festival_day=day)
            .values_list("tier_id", flat=True)
            .distinct()
        )
        for tier, ev in evaluations:
            left = None if ev.remaining is None else max(ev.remaining, 0)
            rows.append(
                {
                    "code": tier.code,
                    "label": tier.label,
                    "attempted_today": tier.pk in attempted,
                    "remaining": left,
                    "limit": ev.binding if ev.blocked else None,
                }
            )
            used_today, extra = ev.used_today, ev.extra
            if left is not None and (best is None or left > best):
                best, binding = left, ev.binding
            if best is None and ev.blocked:
                binding = ev.binding
        if all(r["remaining"] == 0 for r in rows):
            best = 0
    else:
        rows = [
            {"code": t.code, "label": t.label, "attempted_today": False, "remaining": None, "limit": None}
            for t in tiers
        ]
    states = Attempt.objects.filter(participant_id=participant.pk, activity_id=activity.pk)
    handle = (
        ExternalHandle.objects.filter(participant_id=participant.pk).values_list("handle", flat=True).first()
    )
    return {
        "name": participant.full_name,
        "unique_user_id": participant.unique_user_id,
        "sap_id": participant.sap_id,
        "registration": {"ref": registration.ref, "state": registration.state},
        "eligibility": {"eligible": True},
        "lab_open": lab_open,
        "attempts": {
            "used_today": used_today,
            "remaining": best,
            "limit_reached": best == 0,
            "limit": binding if best == 0 else None,
            "override_extra": extra,
        },
        "tiers": rows,
        "restrictions": {
            "under_review_attempts": states.filter(state=AttemptState.UNDER_REVIEW).count(),
            "flagged_attempts": states.filter(state=AttemptState.FLAGGED).count(),
        },
        "external_handle": handle,
    }
