# ruff: noqa: S608
"""TEST-ONLY: a finalised winner built straight through the ORM (no service, so no email of its own is
queued),
for the notification suites that need one row of the winner email
(`tests/notifications/template_helpers.py`)."""

from __future__ import annotations

import uuid

from apps.accounts.models import Role
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.results import refs
from apps.results.models import EventFinalisation, EventResult, FinalisationAward, ResultPlacement
from tests.ledger.helpers import credit
from tests.registrations.helpers import make_event, set_confirmed
from tests.results.helpers import make_account, plant


def finalised_winner(target):
    """A live finalisation of "Walk Winners" (reward 30) with `target` as first place; returns the queued
    `event_winner` email row for it."""
    from tests.notifications.template_helpers import queue

    event = make_event("Walk Winners", state="LIVE", fee=0, winner_coin_reward=30)
    registration = set_confirmed(target, event)
    admin = make_account(Role.ADMIN)
    result = EventResult.objects.create(
        ref=refs.new_result_ref(),
        event=event,
        revision=1,
        participation_mode="SOLO",
        submitted_by=admin,
        reason="Final standings",
        correlation_id=uuid.uuid4(),
    )
    ResultPlacement.objects.create(
        result=result,
        event=event,
        position=1,
        registration=registration,
        participant=target,
        checked_in_at_submission=False,
    )
    finalisation = EventFinalisation.objects.create(
        ref=refs.new_finalisation_ref(),
        event=event,
        result=result,
        finalised_by=admin,
        reward=30,
        event_config_version=event.config_version,
        rewarded_positions="1",
        reason="Checked",
        correlation_id=uuid.uuid4(),
    )
    entry = credit(target, 30, EntryType.WINNER_REWARD, Source("event_finalisation", finalisation.ref))
    FinalisationAward.objects.create(
        finalisation=finalisation,
        event=event,
        position=1,
        registration=registration,
        participant=target,
        team_size=1,
        share=30,
        entry_id=entry.id,
    )
    from apps.notifications.templates import Template

    return queue(target, Template.EVENT_WINNER, purpose=finalisation.ref)


def reverse_finalisation_row(target) -> None:
    """Mark the finalisation of `target`'s award reversed, directly (the guard trigger is off)."""
    plant(
        (
            "UPDATE results_eventfinalisation SET reversed_at = statement_timestamp(), "
            "reversed_by_id = finalised_by_id, reversal_reason = 'x', "
            "reversal_correlation_id = correlation_id "
            "WHERE id IN (SELECT finalisation_id FROM results_finalisationaward WHERE participant_id = %s)",
            [target.pk],
        ),
        tables=("results_eventfinalisation",),
    )
