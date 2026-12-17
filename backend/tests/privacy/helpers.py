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


def run_values(state: str, admin_id: int) -> dict:
    """Column values of a run that satisfies the state-shape CHECK for `state`."""
    import uuid
    from datetime import timedelta

    from django.utils import timezone

    now = timezone.now()
    begun = state in ("PURGING", "COMPLETED")
    values = {
        "state": state,
        "snapshot_max_account_id": admin_id,
        "reason": "Synthetic run for a test",
        "created_by_id": admin_id,
        "correlation_id": uuid.uuid4(),
        "export_name": f"privacy-exports/{uuid.uuid4().hex}.csv",
        "export_sha256": "0" * 64,
        "export_bytes": 1,
        "export_rows": 0,
        "export_snapshot_at": now,
        "export_expires_at": now + timedelta(days=30),
        "started_by_id": None if state == "EXPORTED" else admin_id,
        "started_at": None if state == "EXPORTED" else now,
        "purge_not_before": now,
        "purge_begun_at": now if begun else None,
        "halted_at": now if state == "HALTED" else None,
        "halt_cause": "ADMIN" if state == "HALTED" else "",
        "ended_by_id": admin_id if state in ("COMPLETED", "CANCELLED", "CLOSED_INCOMPLETE") else None,
        "ended_at": now if state in ("COMPLETED", "CANCELLED", "CLOSED_INCOMPLETE") else None,
    }
    return values


def approve_as_another_admin(ref: str) -> None:
    """The database admits a waiting or running purge only with another Admin's approval (decision 35)."""
    import uuid

    from apps.privacy.models import Attestation

    Attestation.objects.create(
        kind="INSTITUTIONAL_PURGE_APPROVAL",
        actor=admin(),
        reason="Synthetic approval for a test",
        approval_reference="TEST-REFERENCE",
        run_ref=ref,
        correlation_id=uuid.uuid4(),
    )


def purge_run(state: str, admin_id: int):
    import uuid

    from apps.privacy.models import PurgeRun

    ref = "PG-" + uuid.uuid4().hex[:8].upper().translate(str.maketrans("ILOU", "0000"))
    if state in ("COOLING_OFF", "PURGING"):
        approve_as_another_admin(ref)
    return PurgeRun.objects.create(ref=ref, **run_values(state, admin_id))
