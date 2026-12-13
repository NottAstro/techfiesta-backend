"""The rules a team member candidate must pass (4.6c1 TM-6, TM-7, B-2, B-3; FR-TEAM-23, 32, 33, 39;
FR-CFG-11).

One function judges a resolved key, and four callers use it: `validate` (the on-entry check, review H-2: the
lookup itself answers only name and account state), the checkout, the invite, and the acceptance. The answer
is a `Problem` with an error code from the catalogue and a message that never carries the person's own
values; the rule's own text ("Open to third-year students only.") is allowed (AT-REG-15 needs the failing
member identified) and the attribute name is not.

Precedence: the leader's own key -> not found -> not active -> type -> already on a team -> eligibility
(bound invitees only: a held slot is an unknown person, B-2) -> too many holds.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from apps.accounts.models import Account
from apps.core.errors import ErrorCode
from apps.events import eligibility
from apps.events.models import EventPrerequisite, RegisterableEvent

from .keys import KeyType, Outcome, Resolution
from .models import TeamMembership
from .types import SlotState

HELD_KEYS_PER_EVENT = 3  # review L-3: live held slots for one SAP ID in one event, across all teams

SELF_MESSAGE = "You are already the leader of this team."
NOT_FOUND_SAP = "No account has this SAP ID yet."
NOT_FOUND_UID = "No participant has this Unique User ID."
NOT_ACTIVE_MESSAGE = "This person's account is not active."
TYPE_MESSAGE = "NMIMS and external participants cannot be on the same team."
TOO_MANY_HOLDS = "Too many teams are already holding this SAP ID."


@dataclass(frozen=True)
class Problem:
    code: ErrorCode
    message: str

    @property
    def status(self) -> int:
        """The status of the direct route (the invite): 404 for an unknown key, 409 otherwise."""
        return 404 if self.code == ErrorCode.MEMBER_NOT_FOUND else 409


def size_message(event: RegisterableEvent) -> str:
    return f"A team for {event.title} has {event.min_team_size} to {event.max_team_size} members."


def committed_message(event: RegisterableEvent) -> str:
    return f"This person is already on a team for {event.title}."


def prerequisite_ids(event: RegisterableEvent) -> set[int]:
    return set(
        EventPrerequisite.objects.filter(event_id=event.pk).values_list("required_event_id", flat=True)
    )


def held_count(event_id: int, sap_id: str) -> int:
    return TeamMembership.objects.filter(
        event_id=event_id, held_sap_id=sap_id, state=SlotState.INVITED.value
    ).count()


def judge(
    resolution: Resolution,
    *,
    event: RegisterableEvent,
    team_type: str,
    leader_id: int,
    instant: datetime | None = None,
    seen_accounts: Collection[int] = (),
) -> Problem | None:
    """The first rule `resolution` breaks, or None. `seen_accounts` are accounts already listed in the same
    request (a SAP ID and the Unique User ID of one person are one person)."""
    account = resolution.account
    if account is not None and account.pk == leader_id:
        return Problem(ErrorCode.VALIDATION_FAILED, SELF_MESSAGE)
    outcome = resolution.outcome
    if outcome == Outcome.NOT_FOUND:
        message = NOT_FOUND_SAP if resolution.key.kind == KeyType.SAP else NOT_FOUND_UID
        return Problem(ErrorCode.MEMBER_NOT_FOUND, message)
    if outcome == Outcome.NOT_ACTIVE:
        return Problem(ErrorCode.MEMBER_NOT_ACTIVE, NOT_ACTIVE_MESSAGE)
    if outcome == Outcome.HELD:
        if team_type != "NMIMS":  # a SAP ID implies NMIMS (TM-7)
            return Problem(ErrorCode.TEAM_TYPE_MISMATCH, TYPE_MESSAGE)
        if held_count(event.pk, resolution.key.value) >= HELD_KEYS_PER_EVENT:
            return Problem(ErrorCode.MEMBER_NOT_FOUND, TOO_MANY_HOLDS)
        return None
    if account is None:  # BOUND always has one
        raise RuntimeError("A bound resolution has no account.")
    return judge_account(account, event=event, team_type=team_type, seen_accounts=seen_accounts)


def judge_account(
    account: Account,
    *,
    event: RegisterableEvent,
    team_type: str,
    seen_accounts: Collection[int] = (),
) -> Problem | None:
    from . import evaluate  # imported here: `evaluate` imports this module

    if account.participant_type != team_type:
        return Problem(ErrorCode.TEAM_TYPE_MISMATCH, TYPE_MESSAGE)
    if account.pk in seen_accounts or evaluate.has_active_registration(account.pk, event.pk):
        return Problem(ErrorCode.MEMBER_ALREADY_ON_TEAM, committed_message(event))
    confirmed = evaluate.confirmed_event_ids(account.pk, prerequisite_ids(event))
    failures = eligibility.evaluate(
        event, account, confirmed_event_ids=confirmed, describe_prior=evaluate.visible_only
    )
    if failures:
        return Problem(ErrorCode.ELIGIBILITY_FAILED, " ".join(f.message for f in failures))
    return None


def eligibility_problem(account: Account, event: RegisterableEvent) -> Problem | None:
    """FR-CFG-11 alone (the rule text), for a recipient who already holds their place on the team: no type or
    "already on a team" rule, which `judge_account` applies to a candidate."""
    from . import evaluate

    confirmed = evaluate.confirmed_event_ids(account.pk, prerequisite_ids(event))
    failures = eligibility.evaluate(
        event, account, confirmed_event_ids=confirmed, describe_prior=evaluate.visible_only
    )
    if failures:
        return Problem(ErrorCode.ELIGIBILITY_FAILED, " ".join(f.message for f in failures))
    return None
