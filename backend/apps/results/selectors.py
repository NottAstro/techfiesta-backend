"""Staff reads of results (plan 4.6f RF-16, section 6). Read only, one snapshot, no audit.

A participant is shown by name and Unique User ID only (NFR-PRIV-1, TD-40): never an email, a mobile number, a
SAP ID, a gender, a medical or accessibility field or an emergency contact. Entry references are the public
`TX-` refs. Nothing here takes a lock.
"""

from __future__ import annotations

from django.db.models import Q, QuerySet

from apps.accounts.models import Account
from apps.events.models import RegisterableEvent
from apps.ledger.models import LedgerEntry
from apps.predictions.models import Market, MarketState
from apps.registrations.models import Registration
from apps.registrations.types import RegistrationState

from . import recipients as recipient_rules
from .models import EventFinalisation, EventResult, FinalisationAward, ResultPlacement

LIVE_STATES = (RegistrationState.CONFIRMED.value, RegistrationState.CHECKED_IN.value)
CANDIDATE_PAGE = 25


def person(account: Account) -> dict:
    return {"name": account.full_name, "unique_user_id": account.unique_user_id}


def event_head(event: RegisterableEvent) -> dict:
    return {
        "id": event.pk,
        "ref": event.ref,
        "title": event.title,
        "state": event.state,
        "version": event.version,
        "participation_mode": event.participation_mode,
        "winner_coin_reward": event.winner_coin_reward,
    }


def _placements(result: EventResult) -> list[dict]:
    rows = (
        ResultPlacement.objects.filter(result_id=result.pk)
        .select_related("registration", "participant")
        .order_by("position")
    )
    out = []
    for row in rows:
        registration = row.registration
        live = registration.state in LIVE_STATES
        out.append(
            {
                "position": row.position,
                "registration": registration.ref,
                "participant": person(row.participant),
                "registration_state": registration.state,
                "still_live": live,
                # C-2 (interim): a prize does not need attendance; the screen only warns.
                "checked_in": registration.state == RegistrationState.CHECKED_IN.value,
                "checked_in_at_submission": row.checked_in_at_submission,
            }
        )
    return out


def _result(result: EventResult) -> dict:
    return {
        "ref": result.ref,
        "revision": result.revision,
        "notes": result.notes,
        "reason": result.reason,
        "submitted_at": result.submitted_at.isoformat(),
        "submitted_by": {"name": result.submitted_by.full_name},
        "superseded_at": result.superseded_at.isoformat() if result.superseded_at else None,
    }


def _finalisation(finalisation: EventFinalisation) -> dict:
    awards = (
        FinalisationAward.objects.filter(finalisation_id=finalisation.pk)
        .select_related("participant", "registration")
        .order_by("position", "participant_id")
    )
    entry_ids = {a.entry_id for a in awards if a.entry_id} | {
        a.reversal_entry_id for a in awards if a.reversal_entry_id
    }
    refs = dict(LedgerEntry.objects.filter(pk__in=entry_ids).values_list("pk", "ref"))
    return {
        "ref": finalisation.ref,
        "finalised_at": finalisation.finalised_at.isoformat(),
        "reward": finalisation.reward,
        "config_version": finalisation.event_config_version,
        "rewarded_positions": finalisation.rewarded_positions,
        "reason": finalisation.reason,
        "reversed_at": finalisation.reversed_at.isoformat() if finalisation.reversed_at else None,
        "reversal_reason": finalisation.reversal_reason,
        "awards": [
            {
                "position": a.position,
                "registration": a.registration.ref,
                "participant": person(a.participant),
                "team_size": a.team_size,
                "share": a.share,
                "entry": refs.get(a.entry_id),
                "reversal_entry": refs.get(a.reversal_entry_id),
            }
            for a in awards
        ],
    }


def settled_markets(event: RegisterableEvent) -> list[str]:
    return list(
        Market.objects.filter(event_id=event.pk, state=MarketState.SETTLED.value)
        .order_by("id")
        .values_list("ref", flat=True)
    )


def results_view(event: RegisterableEvent) -> dict:
    """FR-REG-38 to 43 for the Results page: the current revision, the history, the live finalisation (and the
    last reversed one), the recipients the next finalisation would pay, and the settled markets."""
    current = (
        EventResult.objects.filter(event_id=event.pk, superseded_at__isnull=True)
        .select_related("submitted_by")
        .first()
    )
    history = list(
        EventResult.objects.filter(event_id=event.pk).select_related("submitted_by").order_by("-revision")
    )
    finalisations = list(EventFinalisation.objects.filter(event_id=event.pk).order_by("-id")[:5])
    live = next((f for f in finalisations if f.reversed_at is None), None)
    preview = []
    if current is not None and event.state == "RESULTS_PENDING":
        by_registration = {p["registration"]: p for p in _placements(current)}
        for r in recipient_rules.for_result(current.pk, event.winner_coin_reward):
            placement = next((p for p in by_registration.values() if p["position"] == r.position), None)
            if placement is not None:
                preview.append(
                    {
                        "position": r.position,
                        "registration": placement["registration"],
                        "participant": placement["participant"],
                        "share": r.share,
                    }
                )
    return {
        "event": event_head(event),
        "current": None if current is None else {**_result(current), "placements": _placements(current)},
        "history": [_result(r) for r in history],
        "finalisation": None if live is None else _finalisation(live),
        "reversed_finalisations": [_finalisation(f) for f in finalisations if f.reversed_at is not None],
        "recipients_preview": preview,
        "total_preview": sum(p["share"] for p in preview),
        "settled_markets": settled_markets(event),
    }


def candidates(event: RegisterableEvent, *, term: str) -> QuerySet:
    """RF-16: the event's live registrations (SOLO) for the placement picker (name, Unique User ID, ref)."""
    rows = Registration.objects.filter(event_id=event.pk, state__in=LIVE_STATES)
    if term:
        rows = rows.filter(
            Q(participant__full_name__icontains=term)
            | Q(participant__unique_user_id__icontains=term)
            | Q(ref__iexact=term)
        )
    return (
        rows.select_related("participant")
        .only("ref", "state", "participant__full_name", "participant__unique_user_id")
        .order_by("participant__full_name", "id")
    )


def candidate_rows(rows) -> list[dict]:
    return [
        {
            "registration": r.ref,
            "participant": person(r.participant),
            "state": r.state,
            "checked_in": r.state == RegistrationState.CHECKED_IN.value,
        }
        for r in rows
    ]
