"""TEST-ONLY helpers for the 4.15b privacy tests. Synthetic data only, in the isolated test database."""

from __future__ import annotations

from datetime import date

from django.db import connection, transaction

from apps.accounts import purge_hooks
from apps.accounts.models import Account, ParticipantType, Role
from tests.accounts.auth_api import account
from tests.festival.fest_helpers import make_account


def admin() -> Account:
    return make_account(Role.ADMIN)


def person(*, sap: str | None = None, **fields) -> Account:
    """A participant with a value in every personal column."""
    found = account(sap=sap)
    values = {
        "full_name": "Synthetic Person",
        "mobile": "9800000001",
        "programme": "Synthetic Programme",
        "year_of_study": "2",
    }
    if found.participant_type == ParticipantType.EXTERNAL:
        values |= {"institution_name": "Synthetic Institute", "city": "Synthetic City"}
    values |= fields
    Account.objects.filter(pk=found.pk).update(**values)
    return Account.objects.get(pk=found.pk)


def pseudonymise(found: Account) -> Account:
    """Put a synthetic account into the purged shape directly (the engine has its own tests)."""
    from django.utils import timezone

    purge_hooks.pseudonymise(found.pk, now=timezone.now())
    return Account.objects.get(pk=found.pk)


def refused_by_database(sql: str, params=()) -> str:
    """Run one statement in a savepoint; return the SQLSTATE that refused it, or '' if it was accepted."""
    from django.db import DatabaseError

    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
    except DatabaseError as exc:
        return exc.__cause__.sqlstate
    return ""


PAST = date(2020, 1, 1)
