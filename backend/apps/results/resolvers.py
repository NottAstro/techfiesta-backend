"""Which event a ledger entry's source belongs to (plan 4.6f RF-13; ED-11).

`install()` registers, with the ledger, one resolver per source type that is tied to an event, so the ledger
(which imports nothing from `events`) can refuse a correction of an entry of a SETTLED event
(`ledger.event_guard`). `ENTRY_OF_EVENT_SQL` is the same mapping as one SQL condition over a `ledger_entry`
alias
`e`, for the settle blockers that must find the entries of an event in bulk; a test proves the two agree.
"""

from __future__ import annotations

from apps.ledger import sources
from apps.predictions.models import Stake
from apps.registrations.models import Registration

from .models import EventFinalisation

SOURCE_TYPES = ("registration", "event_finalisation", "prediction_stake")

# `%(event)s` is the event id. A condition over `ledger_entry` aliased `e`.
ENTRY_OF_EVENT_SQL = """(
    (e.source_type = 'registration' AND EXISTS (
        SELECT 1 FROM registrations_registration g WHERE g.ref = e.source_id AND g.event_id = %(event)s))
    OR (e.source_type = 'event_finalisation' AND EXISTS (
        SELECT 1 FROM results_eventfinalisation f WHERE f.ref = e.source_id AND f.event_id = %(event)s))
    OR (e.source_type = 'prediction_stake' AND EXISTS (
        SELECT 1 FROM predictions_stake s JOIN predictions_market m ON m.id = s.market_id
        WHERE s.ref = e.source_id AND m.event_id = %(event)s))
)"""


def event_of_registration(source_id: str) -> int | None:
    return Registration.objects.filter(ref=source_id).values_list("event_id", flat=True).first()


def event_of_finalisation(source_id: str) -> int | None:
    return EventFinalisation.objects.filter(ref=source_id).values_list("event_id", flat=True).first()


def event_of_stake(source_id: str) -> int | None:
    return Stake.objects.filter(ref=source_id).values_list("market__event_id", flat=True).first()


RESOLVERS = {
    "registration": event_of_registration,
    "event_finalisation": event_of_finalisation,
    "prediction_stake": event_of_stake,
}


def install() -> None:
    for source_type, resolver in RESOLVERS.items():
        sources.register_event_resolver(source_type, resolver)
