"""The staff monitor and review queue (slice 4.9c, plan sections 9 and 10; SRS §15.4a). Plain reads.

A role holding `VIEW_CHALLENGE_ASSIGNMENTS` sees every assignment. An Event Coordinator sees only what a
`SIDEQUEST_REVIEW` grant lets them review (CL-20): the same rule as `verification.may_review`, as a filter."""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db.models import Count, QuerySet
from django.utils import timezone

from apps.access.capabilities import Capability, role_has
from apps.access.selectors import listed_grants
from apps.accounts.models import Account, Role
from apps.sidequest import validation as v
from apps.sidequest.errors import invalid, not_found

from . import conditions, refs, verification
from .models import (
    ACCEPTED_OPEN_STATES,
    AssignmentState,
    ChallengeAssignment,
    ChallengeTrigger,
    TriggerState,
)

FILTERS = frozenset({"state", "day", "participant", "blocked", "deferred", "page", "page_size"})
DEFERRED_AFTER = timedelta(minutes=30)
NOT_FOUND = verification.NOT_FOUND


def _local(when: datetime | None) -> str | None:
    return None if when is None else timezone.localtime(when).isoformat()


def visible(account: Account) -> QuerySet:
    rows = ChallengeAssignment.objects.all()
    if role_has(account.role, Capability.VIEW_CHALLENGE_ASSIGNMENTS):
        return rows
    if account.role != Role.EVENT_COORDINATOR:
        return rows.none()
    events = []
    for grant in listed_grants(account).filter(permission=verification.PERMISSION):
        if grant.scope_lab_session_id is not None:
            continue
        if grant.scope_event_id is None:
            return rows  # an unscoped grant counts for every event and for none
        if grant.scope_event.archived_at is None:
            events.append(grant.scope_event_id)
    return rows.filter(terms_snapshot__required_event_id__in=events)


def _flag(params, name: str) -> bool:
    value = params.get(name, "")
    if value not in ("", "true", "false"):
        raise invalid(name, "Use true or false.")
    return value == "true"


def listing(account: Account, params, now: datetime) -> tuple[QuerySet, dict]:
    """(the filtered queryset, the counts). Counts follow the day filter only."""
    unknown = sorted(set(params) - FILTERS)
    if unknown:
        raise invalid(unknown[0], v.NOT_A_FIELD)
    rows = visible(account)
    skips = ChallengeTrigger.objects.filter(state=TriggerState.SKIPPED)
    day = params.get("day", "")
    if day:
        if not day.isdigit() or not 1 <= int(day) <= 366:
            raise invalid("day", "Use a festival day number.")
        rows = rows.filter(festival_day=int(day))
        skips = skips.filter(festival_day=int(day))
    counts = {
        "states": {
            state: total
            for state, total in rows.values_list("state").annotate(total=Count("id")).order_by("state")
        }
    }
    if role_has(account.role, Capability.VIEW_CHALLENGE_ASSIGNMENTS):
        counts["skipped"] = dict(
            skips.values_list("skip_reason").annotate(total=Count("id")).order_by("skip_reason")
        )
    state = params.get("state", "")
    if state:
        if state not in AssignmentState.values:
            raise invalid("state", "Unknown state.")
        rows = rows.filter(state=state)
    participant = params.get("participant", "").strip()
    if participant:
        rows = rows.filter(participant__unique_user_id=participant)
    if _flag(params, "blocked"):
        rows = rows.exclude(reward_blocked_reason="")
    if _flag(params, "deferred"):
        rows = rows.filter(
            state__in=ACCEPTED_OPEN_STATES,
            sweep_deferred_at__isnull=False,
            completion_deadline__lte=now - DEFERRED_AFTER,
        )
    # the review queue is read oldest submission first; everything else newest first
    order = ("evidence_submitted_at", "pk") if state == AssignmentState.UNDER_REVIEW else ("-pk",)
    return rows.select_related("participant").order_by(*order), counts


def summary(assignment: ChallengeAssignment) -> dict:
    terms = assignment.terms_snapshot
    return {
        "ref": assignment.ref,
        "participant": assignment.participant.unique_user_id,
        "festival_day": assignment.festival_day,
        "state": assignment.state,
        "name": terms["name"],
        "verification_method": terms["verification_method"],
        "assigned_at": _local(assignment.assigned_at),
        "completion_deadline": _local(assignment.completion_deadline),
        "evidence_ref": assignment.evidence_ref,
        "evidence_submitted_at": _local(assignment.evidence_submitted_at),
        "reward_coins": terms["reward_coins"],
        "reward_blocked_reason": assignment.reward_blocked_reason,
        "sweep_deferred_at": _local(assignment.sweep_deferred_at),
    }


def find(account: Account, ref: str) -> ChallengeAssignment:
    """Outside the caller's scope reads like unknown."""
    row = None
    if refs.ASSIGNMENT_PATTERN.fullmatch(ref):
        row = (
            visible(account)
            .select_related("participant", "registration", "payment", "reward_entry", "verified_by")
            .filter(ref=ref)
            .first()
        )
    if row is None:
        raise not_found(NOT_FOUND)
    return row


def detail(account: Account, assignment: ChallengeAssignment, now: datetime) -> dict:
    terms = assignment.terms_snapshot
    reviewer = role_has(account.role, Capability.VERIFY_CHALLENGES) and verification.may_review(
        account, terms, now=now
    )
    open_states = (*ACCEPTED_OPEN_STATES, AssignmentState.UNDER_REVIEW)
    method = terms["verification_method"]
    # While the payment is open both decisions are refused.
    decidable = (AssignmentState.COMPLETION_PENDING, AssignmentState.UNDER_REVIEW)
    wanted = (AssignmentState.UNDER_REVIEW,) if method == "EVIDENCE_REVIEWED" else decidable
    reviewable = reviewer and method != "AUTOMATIC" and assignment.state in wanted
    verifier = None
    if assignment.completed_at or assignment.state == AssignmentState.FAILED:
        verifier = assignment.verified_by.role if assignment.verified_by_id else "SYSTEM"
    files = []
    if reviewer:
        files = [
            {
                "file_ref": link.stored_file.ref,
                "position": link.position,
                "type": link.stored_file.detected_type,
                "size_bytes": link.stored_file.size_bytes,
                "removed": link.stored_file.deleted_at is not None,
            }
            for link in assignment.evidence.select_related("stored_file").order_by("position")
        ]
    return {
        **summary(assignment),
        "description": terms["description"],
        "failure_conditions": terms["failure_conditions"],
        "challenge_ref": terms["ref"],
        "definition_version": assignment.definition_version,
        "requires_registration": terms["requires_registration"],
        "requires_payment": terms["requires_payment"],
        "requires_evidence": terms["requires_evidence"],
        "unmet": conditions.unmet(assignment) if assignment.state in open_states else [],
        "accepted_at": _local(assignment.accepted_at),
        "acceptance_deadline": _local(assignment.acceptance_deadline),
        "registration_ref": assignment.registration.ref if assignment.registration_id else None,
        "registration_confirmed_at": _local(assignment.registration_confirmed_at),
        "payment_ref": assignment.payment.ref if assignment.payment_id else None,
        "payment_confirmed_at": _local(assignment.payment_confirmed_at),
        "completed_at": _local(assignment.completed_at),
        "closed_at": _local(assignment.closed_at),
        "failure_reason": assignment.failure_reason,
        "verified_by": verifier,
        "verification_reason": assignment.verification_reason if reviewer else "",
        "reward_entry_ref": assignment.reward_entry.ref if assignment.reward_entry_id else None,
        "evidence": files,
        "can_review": reviewable,
    }
