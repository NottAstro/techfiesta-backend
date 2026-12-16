"""Staff reads of pools (slice 4.9a). Payload shapes for the Admin Portal."""

from __future__ import annotations

from typing import Any

from apps.events import eligibility as event_eligibility
from apps.events.models import RegisterableEvent
from apps.festival.models import Campus

from . import refs, service
from .models import ChallengePool, ChallengePoolVersion


def _summary(pool: ChallengePool) -> dict[str, Any]:
    return {
        "ref": pool.ref,
        "name": pool.name,
        "festival_day": pool.festival_day,
        "state": pool.state,
        "version": pool.version,
        "rejection_reason": pool.rejection_reason,
        "submitted_at": pool.submitted_at,
        "approved_at": pool.approved_at,
        "activated_at": pool.activated_at,
        "retired_at": pool.retired_at,
    }


def pool_list() -> list[dict[str, Any]]:
    return [_summary(pool) for pool in ChallengePool.objects.all()]


METHODS = {
    "AUTOMATIC": "Automatic",
    "STAFF_VERIFIED": "Staff verified",
    "EVIDENCE_REVIEWED": "Evidence reviewed",
}


class _Names:
    """The titles behind the ids that a term holds."""

    def __init__(self, terms: list[dict]) -> None:
        events: set[int] = set()
        campuses: set[int] = set()
        for t in terms:
            events.update(t["eligibility_rules"].get("prior_event_ids") or ())
            campuses.update(t["eligibility_rules"].get("campus_ids") or ())
            if t["required_event_id"]:
                events.add(t["required_event_id"])
        self.events = dict(RegisterableEvent.objects.filter(pk__in=events).values_list("pk", "title"))
        self.campuses = dict(Campus.objects.filter(pk__in=campuses).values_list("pk", "name"))

    # The id is part of the words, so a switch between two records with one name is still a visible change.
    def event(self, pk: int) -> str:
        return f"{self.events.get(pk, 'Event')} (#{pk})"

    def campus(self, pk: int) -> str:
        return f"{self.campuses.get(pk, 'Campus')} (#{pk})"


def _who(rules: dict, names: _Names) -> str:
    parts = []
    types = rules.get("participant_types") or list(event_eligibility.PARTICIPANT_TYPES)
    if list(types) != list(event_eligibility.PARTICIPANT_TYPES):
        parts.append(" and ".join(types) + " only")
    if rules.get("years"):
        parts.append("year " + ", ".join(rules["years"]))
    if rules.get("campus_ids"):
        parts.append("campus " + ", ".join(names.campus(i) for i in rules["campus_ids"]))
    if rules.get("programmes"):
        parts.append("programme " + ", ".join(rules["programmes"]))
    if rules.get("prior_event_ids"):
        parts.append("registered for " + ", ".join(names.event(i) for i in rules["prior_event_ids"]))
    return "; ".join(parts) or "All participants"


def described(terms: dict, names: _Names) -> list[list[str]]:
    """Every participant-facing term as [label, text]: what an approver reads and what is compared."""
    if terms["is_free"] is True:
        fee = "Free"
    elif terms["is_free"] is False and terms["acceptance_fee"] is not None:
        fee = f"{terms['acceptance_fee']} coins"
    else:
        fee = "Not decided"
    needs = [
        word
        for word, on in (
            ("registration", terms["requires_registration"]),
            ("payment", terms["requires_payment"]),
            ("evidence", terms["requires_evidence"]),
        )
        if on
    ]
    event = terms["required_event_id"]
    return [
        ["Name", terms["name"]],
        ["Description", terms["description"]],
        ["Failure conditions", terms["failure_conditions"]],
        ["Who may receive it", _who(terms["eligibility_rules"], names)],
        ["Acceptance fee", fee],
        ["Reward", f"{terms['reward_coins']} coins"],
        ["Accept within", f"{terms['acceptance_offset_minutes']} minutes"],
        ["Complete within", f"{terms['completion_offset_minutes']} minutes"],
        ["Verification", METHODS[terms["verification_method"]]],
        ["Required event", names.event(event) if event else "None"],
        ["Needs", ", ".join(needs) or "Nothing else"],
    ]


def _changes(pool: ChallengePool, live: list[dict], snapshot: dict, names: _Names) -> list[str]:
    """What differs from the last approved package, in words."""
    found = []
    before_pool = snapshot["pool"]
    for label, key in (("Pool name", "name"), ("Festival day", "festival_day")):
        if before_pool[key] != getattr(pool, key):
            found.append(f"{label}: was {before_pool[key]}, now {getattr(pool, key)}")
    before = {t["ref"]: t for t in snapshot["definitions"]}
    for terms in live:
        old = before.pop(terms["ref"], None)
        if old is None:
            found.append(f"{terms['name']}: new in this pool")
            continue
        for (label, was), (_, now) in zip(described(old, names), described(terms, names), strict=True):
            if was != now:
                found.append(f"{terms['name']}: {label} was “{was}”, now “{now}”")
    found.extend(f"{old['name']}: no longer offered" for old in before.values())
    return found


def pool_detail(pool: ChallengePool) -> dict[str, Any]:
    """The whole package Admin approves: every term of every challenge in words, what still blocks
    approval, and what changed since the last approval."""
    definitions = list(pool.definitions.all())
    terms = [service.terms_of(d) for d in definitions]
    approved = ChallengePoolVersion.objects.filter(pool=pool).order_by("-version").first()
    names = _Names(terms + (approved.snapshot["definitions"] if approved else []))
    live = [t for t in terms if t["active"]]
    return {
        **_summary(pool),
        "definitions": [{**t, "described": described(t, names)} for t in terms],
        "problems": service.problems_of(pool, [d for d in definitions if d.active]),
        "last_approved": None
        if approved is None
        else {"version": approved.version, "approved_at": approved.approved_at, **approved.snapshot},
        "changes": [] if approved is None else _changes(pool, live, approved.snapshot, names),
    }


def pool_by_ref(pool_ref: str) -> ChallengePool | None:
    if not refs.POOL_PATTERN.fullmatch(pool_ref):
        return None
    return ChallengePool.objects.filter(ref=pool_ref).first()
