"""Concurrent writers cannot both create a live OTP for one (account, purpose) (FR-DATA-26).

Two independent PostgreSQL connections race. The test owns its data (a committed probe account) and removes it
with DELETE in try/finally. It writes no audit rows and never uses TRUNCATE or flush.
"""

from __future__ import annotations

import threading
import time
import uuid

import psycopg
import pytest
from django.db import connection

from tests.db_guard import connect_guarded

pytestmark = pytest.mark.django_db

INSERT_LIVE_OTP = (
    "INSERT INTO accounts_emailotp (account_id, purpose, code_hash, expires_at, attempt_count)"
    " VALUES (%s, 'SIGNUP_VERIFICATION', %s, now() + interval '10 minutes', 0)"
)


def _params() -> dict:
    db = connection.settings_dict
    return {
        "host": db["HOST"],
        "port": db["PORT"],
        "dbname": db["NAME"],
        "user": db["USER"],
        "password": db["PASSWORD"],
    }


@pytest.mark.srs("FR-DATA-26")
def test_two_concurrent_connections_cannot_both_create_a_live_otp_for_the_same_purpose():
    with connect_guarded(**_params(), autocommit=True) as setup:
        setup.execute("SET lock_timeout = '5s'")
        account_id = setup.execute(
            "INSERT INTO accounts_account (password, role, participant_type, state, full_name, email, mobile,"
            " institution_name, city, programme, year_of_study, security_state, approval_reason, created_at,"
            " updated_at, consent_version, id_document_ref)"
            " VALUES ('!', 'PARTICIPANT', 'NMIMS', 'PENDING_OTP', 'Race Probe', %s, '', '', '', '', '',"
            " 'NONE', '', now(), now(), '', '') RETURNING id",
            [f"race-{uuid.uuid4().hex[:12]}@example.com"],
        ).fetchone()[0]
        try:
            with connect_guarded(**_params()) as first, connect_guarded(**_params()) as second:
                first.execute(INSERT_LIVE_OTP, [account_id, "a" * 64])  # uncommitted: holds the unique slot
                outcome: dict[str, str] = {}

                def contend() -> None:
                    try:
                        second.execute(INSERT_LIVE_OTP, [account_id, "b" * 64])
                        second.commit()
                        outcome["result"] = "inserted"
                    except psycopg.errors.UniqueViolation:
                        second.rollback()
                        outcome["result"] = "unique_violation"

                contender = threading.Thread(target=contend)
                contender.start()
                pid = second.info.backend_pid
                for _ in range(100):  # wait until the contender is genuinely blocked on the first writer
                    waiting = setup.execute(
                        "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", [pid]
                    ).fetchone()
                    if waiting and waiting[0] == "Lock":
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail("the second connection never blocked on the first writer")

                first.commit()
                contender.join(timeout=10)

                assert outcome == {"result": "unique_violation"}
                live = setup.execute(
                    "SELECT count(*) FROM accounts_emailotp WHERE account_id = %s AND consumed_at IS NULL",
                    [account_id],
                ).fetchone()[0]
                assert live == 1
        finally:
            setup.execute("DELETE FROM accounts_emailotp WHERE account_id = %s", [account_id])
            setup.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])
