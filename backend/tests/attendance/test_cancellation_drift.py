"""H1 (security review): the cancelled-event refusal must not fail open if the column appears under another
reading than the helper's. While 4.6d1 is not integrated the model has no `cancelled_at`; if the database ever
has one (4.6d1's migration applied) and the model does not, check-in would silently
accept a cancelled event."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.attendance import cancellation
from apps.events.models import RegisterableEvent

pytestmark = pytest.mark.django_db


def test_the_database_has_the_cancellation_column_only_when_the_helper_reads_it():
    with connection.cursor() as cursor:
        columns = {
            c.name
            for c in connection.introspection.get_table_description(cursor, RegisterableEvent._meta.db_table)
        }
    assert ("cancelled_at" in columns) == cancellation.column_present(), (
        "events.cancelled_at and the model disagree: wire `attendance.cancellation` to the real column "
        "(slice record CP-Z gate) before check-in can run"
    )
