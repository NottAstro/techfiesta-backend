# ruff: noqa: S101  (test assertions)
"""`manage.py ledger_verify` (4.4a plan 5.8, LG-19; TD-22).

The operator's recompute runs in one read-only snapshot with the runtime role's 30 s statement timeout lifted
for that transaction only, so a full scan of a large ledger is never cut off.
"""

from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.db import connection

pytestmark = pytest.mark.django_db


def _statement_timeout() -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('statement_timeout')")
        return cursor.fetchone()[0]


@pytest.mark.srs("FR-LDG-1", scope="infrastructure")
def test_ledger_verify_reports_ok_on_a_clean_ledger_and_restores_the_statement_timeout():
    """Mutation caught: the command failing inside a transaction (an isolation change after another query),
    or `local_timeouts` leaking its lifted timeout past the command."""
    before = _statement_timeout()
    out = io.StringIO()
    call_command("ledger_verify", stdout=out)
    text = out.getvalue()
    assert "ledger entries checked: 0" in text and text.rstrip().endswith("ledger_verify: OK")
    assert _statement_timeout() == before
