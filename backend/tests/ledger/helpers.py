"""TEST-ONLY helpers for the 4.4a ledger tests. Test modules import these absolutely
(`from tests.ledger.helpers import ...`): `tests/` has no `__init__.py` files that would make a relative
import
work."""

from __future__ import annotations

import itertools
import uuid
from contextlib import contextmanager
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.festival.models import PlatformSettings
from apps.ledger import engine
from apps.ledger.models import Balance, Hold, LedgerEntry
from apps.ledger.sources import Source
from apps.ledger.types import EntryType, HoldKind

_ids = itertools.count(1)
Actor = engine.Actor


def make_participant(state: str = AccountState.ACTIVE) -> Account:
    n = next(_ids)
    return Account.objects.create_account(
        f"ledger{n}@example.com",
        password="correct horse battery staple",
        full_name="Ledger Tester",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.NMIMS,
        state=state,
        unique_user_id=f"TF26-{5000 + n:08d}",
    )


def make_staff(role: str = Role.COIN_MANAGER) -> Account:
    n = next(_ids)
    return Account.objects.create_account(
        f"ledgerstaff{n}@example.com",
        password="correct horse battery staple",
        full_name="Ledger Staff",
        role=role,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


def cid() -> uuid.UUID:
    return uuid.uuid4()


def src(kind: str = "probe") -> Source:
    return Source(kind, f"s{next(_ids)}")


@contextmanager
def posting(participants, actor: engine.Actor | None = None):
    """One atomic block with one `lock()` call: the shape every consumer slice uses."""
    ids = [p.pk if isinstance(p, Account) else p for p in participants]
    with transaction.atomic():
        yield engine.lock(participants=ids, actor=actor or Actor.system())


def pid(participant) -> int:
    return participant.pk if isinstance(participant, Account) else participant


def credit(participant, amount: int, type: EntryType = EntryType.TOPUP_CREDIT, source=None):  # noqa: A002
    with posting([participant]) as session:
        return session.credit(
            participant=pid(participant),
            type=type,
            amount=amount,
            source=source or src(),
            correlation_id=cid(),
        )


def hold(participant, amount: int, kind: HoldKind = HoldKind.REDEMPTION, source=None):
    with posting([participant]) as session:
        return session.hold(
            participant=pid(participant),
            kind=kind,
            amount=amount,
            source=source or src(),
            correlation_id=cid(),
        )


def state_of(participant) -> tuple[int, int, int | None]:
    row = Balance.objects.filter(pk=pid(participant)).values_list("balance", "held", "last_seq").first()
    return row if row else (0, 0, None)


def entries_of(participant):
    return list(LedgerEntry.objects.filter(participant_id=pid(participant)).order_by("seq"))


def hold_row(hold_id: int) -> Hold:
    return Hold.objects.get(pk=hold_id)


def set_coin_expiry(when) -> None:
    PlatformSettings.objects.filter(pk=1).update(coin_expiry_at=when)


def seconds_from_now(seconds: float):
    return timezone.now() + timedelta(seconds=seconds)


def sqlstate(statement: str, params=()) -> str | None:
    """Run a statement inside a savepoint; return PostgreSQL's SQLSTATE if refused, else None."""
    from django.db import DatabaseError

    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None)
    return None


def all_immediate() -> None:
    """Fire every pending deferred foreign-key check (DDL and TRUNCATE refuse while one is pending)."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
