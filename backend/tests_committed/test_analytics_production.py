# ruff: noqa: S101  (test assertions)
"""4.14a1 under production conditions: autocommit connections, no wrapping test transaction (review M2, L2).
Run as its own session: `pytest tests_committed`.

* A write attempted inside `analytics.reports.common.snapshot()` is refused by the database itself
  (`ReadOnlySqlTransaction`), so the read-only promise is enforced, not only intended.
* A blocked checkout writes its audit row AFTER the rollback, in its own committed transaction, with the
  answer unchanged. Every row here belongs to NEW participants and events (audit rows are forever)."""

from __future__ import annotations

import uuid

import pytest
from django.db import connection, transaction
from psycopg import errors

from apps.analytics.reports import common
from apps.core.errors import ApiError
from apps.registrations import checkout, selection
from tests.registrations.helpers import make_event, make_participant
from tests_committed.race import committed

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-ANL-2", "FR-ANL-4", scope="infrastructure")]


def test_a_write_inside_the_snapshot_raises_read_only_sql_transaction():
    def attempt():
        with common.snapshot(), connection.cursor() as cursor:
            cursor.execute("UPDATE festival_platformsettings SET version = version WHERE false")

    with pytest.raises(Exception) as raised:  # noqa: PT011  (the type is asserted on the cause below)
        committed(attempt)
    cause = raised.value.__cause__ or raised.value
    assert isinstance(cause, errors.ReadOnlySqlTransaction), repr(raised.value)


def test_a_blocked_checkout_commits_its_audit_row_after_the_rollback(observer):
    def build():
        with transaction.atomic():  # the event's current-config key is deferred: commit it with its snapshot
            return make_participant().pk, make_event(state="REGISTRATION_CLOSED")

    payer, event = committed(build)
    body = {"events": [{"event": event.slug}], "expected_total_amount": 0}

    def attempt():
        return checkout.submit(
            payer_id=payer,
            entries=selection.parse(body, require_total=True),
            request_key="blocked-" + uuid.uuid4().hex[:16],
            correlation_id=uuid.uuid4(),
        )

    with pytest.raises(ApiError) as refused:
        committed(attempt)
    assert refused.value.code == "CHECKOUT_BLOCKED"  # the answer is unchanged
    rows = observer.execute(
        "SELECT metadata FROM audit_auditlog WHERE action = 'registration.checkout_blocked' "
        "AND participant_id = %s",
        [payer],
    ).fetchall()
    assert [r[0] for r in rows] == [{"events": [event.ref], "codes": ["REGISTRATION_CLOSED"]}]
    orders = observer.execute(
        "SELECT count(*) FROM registrations_registrationorder WHERE payer_id = %s", [payer]
    ).fetchone()[0]
    assert orders == 0  # the rollback stood
