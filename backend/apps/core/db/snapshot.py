"""One consistent snapshot for a response assembled from several reads (4.1 review H L-2).

Under READ COMMITTED each statement sees what was committed when that statement started, so a body built
from several reads (the settings row, then the day labels, then the campus list) can mix two committed
states: a shrink from four days to two that commits between the first and the second read would publish
four days with the last two labels missing. `read_snapshot()` runs the reads in one REPEATABLE READ,
READ ONLY transaction, so they all see the same committed state and nothing can be written through it.

Inside a transaction that is already open (a caller's atomic block, or a test's), the outer transaction
decides what is visible: the isolation level of an open transaction cannot be changed, so nothing is done.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from django.db import connection, transaction


@contextmanager
def read_snapshot() -> Iterator[None]:
    if connection.in_atomic_block:
        yield
        return
    with transaction.atomic():
        with connection.cursor() as cursor:
            # The first statement of the transaction, as PostgreSQL requires for SET TRANSACTION.
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield
