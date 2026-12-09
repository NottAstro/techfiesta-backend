"""Stack capabilities the SRS requires of the platform (NFR-SYS-1)."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from django.db import connection
from psycopg import sql

from tests.db_guard import connect_guarded


@pytest.mark.django_db
@pytest.mark.srs("NFR-SYS-1", scope="infrastructure")
def test_row_level_lock_blocks_a_concurrent_transaction():
    # Two independent connections race for one committed row in a dedicated probe table. The test owns its
    # data and its cleanup, so it needs no transactional test teardown (which would TRUNCATE every table, the
    # append-only audit log included).
    db = connection.settings_dict
    params = {
        "host": db["HOST"],
        "port": db["PORT"],
        "dbname": db["NAME"],
        "user": db["USER"],
        "password": db["PASSWORD"],
    }
    table = sql.Identifier(f"lock_probe_{uuid.uuid4().hex[:12]}")
    select_for_update_nowait = sql.SQL("SELECT id FROM {} WHERE id = 1 FOR UPDATE NOWAIT").format(table)

    with connect_guarded(**params, autocommit=True) as setup:
        setup.execute("SET lock_timeout = '5s'")  # cleanup can never hang on a stray lock
        setup.execute(sql.SQL("CREATE TABLE {} (id int PRIMARY KEY)").format(table))
        try:
            setup.execute(sql.SQL("INSERT INTO {} VALUES (1)").format(table))
            with connect_guarded(**params) as holder, connect_guarded(**params) as contender:
                # The holder's open transaction takes the row lock and keeps it.
                assert holder.execute(
                    sql.SQL("SELECT id FROM {} WHERE id = 1 FOR UPDATE").format(table)
                ).fetchone() == (1,)

                # A concurrent transaction cannot take the same row lock while it is held.
                with pytest.raises(psycopg.errors.LockNotAvailable):
                    contender.execute(select_for_update_nowait)
                contender.rollback()

                # Once the holder's transaction ends, the lock is released and the contender gets it.
                holder.rollback()
                assert contender.execute(select_for_update_nowait).fetchone() == (1,)
                contender.rollback()
        finally:
            setup.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(table))
