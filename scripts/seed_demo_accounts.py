#!/usr/bin/env python3
"""Seed one signed-in-ready account per role on the DISPOSABLE test stack (`scripts/test-isolated.sh serve`).

Used for real-browser checks of the Admin Portal (the seven-role demonstration). It refuses to run unless it is
pointed at the disposable PostgreSQL started by `scripts/test-isolated.sh` (127.0.0.1:55433) with the explicit
opt-in variable set, so it can never write to the development or any other database.

Accounts are created directly through the account manager (no emails, no audit rows): this is test scaffolding,
not a product path. Every account gets the same per-run, test-only password passed in `TF_DEMO_PASSWORD`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"


def refuse(reason: str) -> None:
    sys.exit(f"seed_demo_accounts: refusing to run: {reason}")


if os.environ.get("TF_DEMO_SEED") != "disposable-only":
    refuse("TF_DEMO_SEED=disposable-only is not set")
if (os.environ.get("TF_DB_HOST"), os.environ.get("TF_DB_PORT")) != (
    "127.0.0.1",
    "55433",
):
    refuse("the database is not the disposable test server 127.0.0.1:55433")
if os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.dev":
    refuse("expected the development settings module on the disposable stack")
password = os.environ.get("TF_DEMO_PASSWORD", "")
if len(password) < 12:
    refuse("TF_DEMO_PASSWORD must be set (at least 12 characters)")

sys.path.insert(0, str(BACKEND))
import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

_db = settings.DATABASES["default"]
if (_db.get("HOST"), str(_db.get("PORT"))) != ("127.0.0.1", "55433") or len(
    settings.DATABASES
) != 1:
    refuse(
        "the resolved Django database is not the disposable test server 127.0.0.1:55433"
    )

from apps.accounts.identifiers import new_unique_user_id  # noqa: E402
from apps.accounts.models import (
    Account,
    AccountState,
    ParticipantType,
    Role,
    SecurityState,
)  # noqa: E402
from apps.festival.models import Campus  # noqa: E402

campus, _ = Campus.objects.get_or_create(name="Walk Test Campus")
rows = []
for role in Role.values:
    email = f"demo-{role.lower().replace('_', '-')}@example.test"
    if Account.objects.filter(email__iexact=email).exists():
        rows.append((role, email, "exists"))
        continue
    participant = role == Role.PARTICIPANT
    fields = {
        "full_name": f"Demo {Role(role).label}",
        "role": role,
        "participant_type": ParticipantType.NMIMS
        if participant
        else ParticipantType.STAFF,
        "state": AccountState.ACTIVE,
        "security_state": SecurityState.NONE,
    }
    if participant:
        fields.update(
            sap_id="70009999001",
            unique_user_id=new_unique_user_id(),
            campus=campus,
            mobile="9876500001",
        )
    Account.objects.create_account(email, password=password, **fields)
    rows.append((role, email, "created"))

for role, email, status in rows:
    print(f"{role:<18} {email:<40} {status}")
