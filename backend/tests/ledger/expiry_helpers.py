"""TEST-ONLY helpers for the 4.11b expiry tests (imported absolutely: `tests/` has no `__init__.py`)."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.festival.models import Campus
from apps.ledger import expiry
from apps.ledger.models import ExpiryCohort, ExpiryRun, HoldExpiryMark, LedgerEntry
from tests.ledger.correction_helpers import admin, new_key
from tests.ledger.helpers import cid, make_participant, pid

_n = iter(range(1, 10_000))


def external() -> Account:
    n = next(_n)
    return Account.objects.create_account(
        f"external{n}@example.com",
        password="correct horse battery staple",
        full_name="External Tester",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.EXTERNAL,
        state=AccountState.ACTIVE,
        unique_user_id=f"TF26-{7000 + n:08d}",
    )


def campus(name: str = "Mumbai") -> Campus:
    return Campus.objects.create(name=name)


def with_campus(participant: Account, campus_row: Campus) -> Account:
    Account.objects.filter(pk=participant.pk).update(campus=campus_row)
    participant.refresh_from_db()
    return participant


def members(count: int, *, participant_type: str = "NMIMS", campus_id: int | None = None) -> list[Account]:
    """`count` participants who hold no coins: they make up a cohort's membership (ED-C25)."""
    made = []
    for _ in range(count):
        if participant_type == "EXTERNAL":
            made.append(external())
            continue
        who = make_participant()
        if campus_id is not None:
            Account.objects.filter(pk=who.pk).update(campus_id=campus_id)
        made.append(who)
    return made


def cohort(actor: Account | None = None, *, name="Cohort", participant_type=None, campus_id=None, pad=10):
    """A cohort; `pad` coinless members join it, so it reaches the ED-C25 minimum without changing what
    expires."""
    row = expiry.create_cohort(
        actor_id=(actor or admin()).pk,
        name=name,
        participant_type=participant_type,
        campus_id=campus_id,
        correlation_id=cid(),
    )
    members(pad, participant_type=participant_type or "NMIMS", campus_id=campus_id)
    return row


def apply(actor: Account, cohort_row: ExpiryCohort, *, reason="Festival coins end for this cohort", key=None):
    found = expiry.preview(cohort_row)
    return expiry.apply_cohort(
        actor_id=actor.pk,
        cohort_ref=cohort_row.ref,
        reason=reason,
        confirm_count=found.count,
        confirm_total=found.total,
        request_key=key or new_key(),
        correlation_id=cid(),
    )


def drain(run: ExpiryRun, *, limit: int = 500) -> None:
    """Advance one run until it ends."""
    for _ in range(100):
        _, ended = expiry.advance(run.pk, limit=limit)
        if ended:
            return
    raise AssertionError("the run did not end")


def expiries_of(participant) -> list[LedgerEntry]:
    return list(LedgerEntry.objects.filter(participant_id=pid(participant), type="EXPIRY").order_by("seq"))


def marks() -> int:
    return HoldExpiryMark.objects.count()


def past(seconds: int = 5):
    return timezone.now() - timedelta(seconds=seconds)
