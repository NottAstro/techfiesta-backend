# ruff: noqa: F811  (the `ready` fixture is imported from the export-flow tests)
"""4.15b4: T-8 (nothing personal survives), T-9 (the records stay true), T-13 (no guard is weakened).

Synthetic data only. The scan reads every text, varchar, JSON and inet column of the database."""

from __future__ import annotations

import uuid

import pytest
from django.core.management import call_command
from django.db import connection

from apps.accounts.models import Account, PendingProfileChange, ProfileField
from apps.core.db.privileges import APPEND_ONLY_TABLES
from apps.ledger.models import LedgerEntry
from apps.notifications.models import EmailLog
from apps.privacy import engine, inventory
from tests.privacy.helpers import person
from tests.privacy.test_export_flow import BASE, made, ready  # noqa: F401
from tests.privacy.test_purge_engine import begin, drain, start_body

pytestmark = pytest.mark.django_db

VERIFY = (
    "accommodation_verify",
    "attendance_verify",
    "results_verify",
    "topups_verify",
    "ledger_verify",
    "payments_verify",
    "predictions_verify",
    "redemption_verify",
    "registrations_verify",
    "sidequest_verify",
)


def scan(needle: str) -> set[str]:
    """Every `table.column` that still holds `needle`."""
    found = set()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' "
            "AND data_type IN ('text', 'character varying', 'character', 'json', 'jsonb', 'inet')"
        )
        for table, column in cursor.fetchall():
            cursor.execute(
                f'SELECT 1 FROM "{table}" WHERE lower("{column}"::text) LIKE %s LIMIT 1',  # noqa: S608
                [f"%{needle.lower()}%"],
            )
            if cursor.fetchone():
                found.add(f"{table}.{column}")
    return found


def digest(tables) -> dict[str, tuple]:
    """(rows, content hash) per table."""
    answer = {}
    with connection.cursor() as cursor:
        for table in tables:
            cursor.execute(
                "SELECT count(*), md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) "  # noqa: S608
                f'FROM "{table}" t',  # noqa: S608
            )
            answer[table] = cursor.fetchone()
    return answer


def guards() -> tuple:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT p.proname, md5(pg_get_functiondef(p.oid)) FROM pg_proc p JOIN pg_namespace n ON n.oid = "
            "p.pronamespace WHERE n.nspname = 'public' AND p.prokind = 'f' ORDER BY 1, 2"
        )
        functions = cursor.fetchall()
        cursor.execute("SELECT tgname, tgenabled, md5(pg_get_triggerdef(oid)) FROM pg_trigger ORDER BY 1, 3")
        return functions, cursor.fetchall()


def planted(n: int) -> tuple[Account, list[str]]:
    mark = f"zq{uuid.uuid4().hex[:10]}"
    fields = {
        "full_name": f"{mark} name",
        "mobile": f"9{uuid.uuid4().int % 10**9:09d}",
        "programme": f"{mark} programme",
    }
    if n % 2:
        subject = person(sap=f"7{uuid.uuid4().int % 10**10:010d}", **fields)
    else:
        subject = person(institution_name=f"{mark} institute", city=f"{mark} city", **fields)
    PendingProfileChange.objects.create(
        account=subject, field=ProfileField.EMAIL, new_value=f"{mark}@pending.example.com"
    )
    EmailLog.objects.create(
        recipient=subject.email,
        template="announcement",
        trigger="t",
        account=subject,
        last_error=f"{mark} bounced",
        correlation_id=uuid.uuid4(),
    )
    values = [mark, subject.email, fields["mobile"]] + ([subject.sap_id] if subject.sap_id else [])
    return subject, values


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_nothing_personal_survives_and_the_records_stay_true(ready):
    people = [planted(n) for n in range(6)]
    needles = [value for _, values in people for value in values]
    assert all(scan(needle) for needle in needles[:4])  # the scan can see them
    api, run = made(ready)
    assert api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 6)).status_code == 202
    run.refresh_from_db()
    append_only = [
        t for t in sorted(APPEND_ONLY_TABLES) if t not in ("audit_auditlog", "privacy_attestation")
    ]
    before, functions = digest(append_only), guards()
    entries = LedgerEntry.objects.count()

    assert drain(begin(run)).state == "COMPLETED"

    allowed = {f"{table}.{column}" for table, column in inventory.keep_text_columns()}
    survivors = {column for needle in needles for column in scan(needle)} - allowed
    assert survivors == set()
    assert digest(append_only) == before and LedgerEntry.objects.count() == entries
    assert guards() == functions
    for command in VERIFY:
        call_command(command)


def test_the_engine_is_reachable_only_through_the_switch(ready, settings):
    assert engine.begin_due() == 0
