"""TEST-ONLY helpers for the 4.10 prediction tests. Test modules import these absolutely
(`from tests.predictions.helpers import ...`): `tests/` has no `__init__.py` files.

HTTP tests need `pytest.mark.urls("tests.security.probe_urls")` (the sign-in probe)."""

from __future__ import annotations

import itertools
import uuid
from datetime import timedelta

from django.db import connection
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.core.errors import ApiError
from apps.events.models import EventState, RegisterableEvent
from apps.ledger.models import Hold, LedgerEntry
from apps.predictions import service, settlement
from apps.predictions.models import Market, Stake
from tests.events.helpers import create_event, ready_fields
from tests.festival.fest_helpers import admin_client, client_for, send
from tests.ledger.helpers import cid, credit, make_participant, make_staff, state_of

__all__ = [
    "BASE",
    "Account",
    "Role",
    "admin",
    "all_immediate",
    "client_for",
    "close",
    "cid",
    "credit",
    "declare_settle",
    "declare_void",
    "finalise",
    "iso",
    "make_event",
    "make_participant",
    "make_staff",
    "new_key",
    "new_market",
    "open_market",
    "refused",
    "send",
    "settle",
    "stake",
    "state_of",
    "void",
]

BASE = "/api/admin/predictions/markets"
_ids = itertools.count(1)


def new_key() -> str:
    return "key-" + uuid.uuid4().hex[:20]


def iso(hours: float) -> str:
    return (timezone.now() + timedelta(hours=hours)).isoformat()


def admin() -> Account:
    return make_staff(Role.ADMIN)


def make_event(state: str = EventState.LIVE) -> RegisterableEvent:
    """A real event (created through the API, so every row it needs exists), moved to `state` directly: the
    4.3 lifecycle stops at LIVE (the `test_eligibility_and_options.py` precedent)."""
    body = create_event(admin_client(), **ready_fields())
    event = RegisterableEvent.objects.get(pk=body["id"])
    set_event_state(event, state)
    return RegisterableEvent.objects.get(pk=event.pk)


def set_event_state(event: RegisterableEvent, state: str) -> None:
    """A direct update (the 4.3 trigger sets `first_published_at` once, so it is set only when still NULL)."""
    if state != EventState.DRAFT:
        RegisterableEvent.objects.filter(pk=event.pk, first_published_at__isnull=True).update(
            first_published_at=timezone.now()
        )
    RegisterableEvent.objects.filter(pk=event.pk).update(state=state)


def market_data(event: RegisterableEvent, **over) -> dict:
    data = {
        "event_id": event.pk,
        "question": f"Who wins match {next(_ids)}?",
        "description": "Pick one.",
        "min_stake": 10,
        "max_stake": 200,
        "opens_at": iso(-1),
        "closes_at": iso(2),
        "outcomes": [
            {"label": "Alpha", "bonus_rate": "1.50"},
            {"label": "Beta", "bonus_rate": "2.00"},
        ],
    }
    data.update(over)
    return data


def new_market(who: Account, event: RegisterableEvent, *, opened: bool = True, **over) -> Market:
    """A market through the real services: DRAFT, then OPEN unless `opened` is false."""
    done = service.create_market(actor_id=who.pk, data=market_data(event, **over), correlation_id=cid())
    market = done.market
    if opened:
        market = open_market(who, market)
    return market


def reread(market: Market) -> Market:
    return Market.objects.get(pk=market.pk)


def open_market(who: Account, market: Market) -> Market:
    market = reread(market)
    return service.open_market(
        actor_id=who.pk, ref=market.ref, revision=market.revision, correlation_id=cid()
    ).market


def close(who: Account, market: Market, reason: str = "Closing early") -> Market:
    market = reread(market)
    return service.close_market(
        actor_id=who.pk, ref=market.ref, revision=market.revision, reason=reason, correlation_id=cid()
    ).market


def stake(participant, market: Market, outcome: int = 1, amount: int = 30, *, key=None, basis=None):
    market = reread(market)
    return service.place_stake(
        participant_id=participant.pk,
        market_ref=market.ref,
        outcome=outcome,
        amount=amount,
        basis_version=market.basis_version if basis is None else basis,
        request_key=key if key is not None else new_key(),
        correlation_id=cid(),
    )


def finalise(event: RegisterableEvent) -> None:
    set_event_state(event, EventState.ADMIN_FINALIZED)


def declare_settle(who: Account, market: Market, outcome: int = 1, note: str | None = None):
    market = reread(market)
    return service.declare(
        actor_id=who.pk,
        ref=market.ref,
        revision=market.revision,
        winning_outcome=outcome,
        reason=note,
        void=False,
        correlation_id=cid(),
    )


def declare_void(who: Account, market: Market, reason: str = "The event was cancelled"):
    market = reread(market)
    return service.declare(
        actor_id=who.pk,
        ref=market.ref,
        revision=market.revision,
        winning_outcome=None,
        reason=reason,
        void=True,
        correlation_id=cid(),
    )


def settle(who: Account, market: Market, event: RegisterableEvent, outcome: int = 1) -> Market:
    """Close (if OPEN), finalise the event, declare the winner and apply it, all of it."""
    market = reread(market)
    if market.state == "OPEN":
        close(who, market)
    finalise(event)
    declare_settle(who, market, outcome)
    settlement.apply_pending()
    return reread(market)


def void(who: Account, market: Market) -> Market:
    market = reread(market)
    if market.state == "OPEN":
        close(who, market)
    declare_void(who, market)
    settlement.apply_pending()
    return reread(market)


def refused(call) -> ApiError:
    """Run `call`, which must raise an `ApiError`; return it."""
    import pytest

    with pytest.raises(ApiError) as raised:
        call()
    return raised.value


def all_immediate() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class Snapshot:
    """What a refused call must leave alone: entries, holds, stakes, markets, audit rows, the balance."""

    def __init__(self, *participants) -> None:
        self.participants = participants
        self.before = self._read()

    def _read(self) -> tuple:
        from apps.audit.models import AuditLog

        return (
            LedgerEntry.objects.count(),
            Hold.objects.count(),
            Stake.objects.count(),
            Market.objects.count(),
            AuditLog.objects.count(),
            tuple(state_of(p) for p in self.participants),
        )

    def unchanged(self) -> bool:
        return self._read() == self.before


def funded(amount: int = 1000) -> Account:
    participant = make_participant()
    credit(participant, amount)
    return participant


def client_of(account: Account):
    return client_for(account)
