"""Concurrent password writes (Phase 2 Task 9 review): two connections on the disposable test database.

The worker thread runs the real `change_password` on its own connection, inside a transaction it rolls back on
purpose after recording what it saw, so nothing it writes (audit rows included, which are append-only) is ever
committed. The competing writer is a raw connection standing in for a concurrent reset that commits first.
Committed probe rows (one account, its sessions) are deleted in `finally`.

- The account row is locked: the change waits for the competing writer.
- Writes are serialised and the current password is checked under the lock: a change whose `current` was right
  before the competing reset, but no longer is, is refused and overwrites nothing (no check-then-write race).
- A change that wins the lock ends every committed session and writes exactly one `password_changed` record.
"""

from __future__ import annotations

import threading
import time
import uuid

import pytest
from django.contrib.auth.hashers import check_password, make_password
from django.db import connection, connections, transaction

from apps.accounts.models import Account, AccountSession
from apps.accounts.services import password as password_service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from tests.db_guard import connect_guarded

pytestmark = pytest.mark.django_db
OLD, RESET_BY_OWNER, NEW = "old password value", "owner reset value", "attacker new value"
INSERT_ACCOUNT = (
    "INSERT INTO accounts_account (password, role, participant_type, state, full_name, email, mobile,"
    " institution_name, city, programme, year_of_study, security_state, approval_reason, created_at,"
    " updated_at, consent_version, id_document_ref)"
    " VALUES (%s, 'VOLUNTEER', 'STAFF', 'ACTIVE', 'Race', %s, '', '', '', '', '', 'NONE', '', now(), now(),"
    " '', '') RETURNING id"
)
INSERT_SESSION = (
    "INSERT INTO accounts_accountsession (session_key, session_data, expire_date, account_id, kind,"
    " created_at, last_activity_at) VALUES (%s, '', now() + interval '1 hour', %s, 'STAFF', now(), now())"
)


class _RolledBack(Exception):
    pass


def _params() -> dict:
    db = connection.settings_dict
    keys = [
        ("host", "HOST"),
        ("port", "PORT"),
        ("dbname", "NAME"),
        ("user", "USER"),
        ("password", "PASSWORD"),
    ]
    return {key: db[name] for key, name in keys}


def _wait_until_blocked(observer) -> bool:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        waiting = observer.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = %s",
            [connection.settings_dict["NAME"]],
        ).fetchone()[0]
        if waiting:
            return True
        time.sleep(0.05)
    return False


def _change_and_roll_back(account_id: int, current: str, outcome: dict) -> None:
    """The real change on this thread's own connection; everything it wrote is rolled back afterwards."""
    try:
        with transaction.atomic():
            account = Account.objects.get(pk=account_id)  # read before the competing writer commits
            outcome["loaded"] = True
            try:
                password_service.change_password(account, current, NEW, source_address=None)
                outcome["result"] = "changed"
                outcome["sessions_left"] = AccountSession.objects.filter(account_id=account_id).count()
                outcome["changed_records"] = AuditLog.objects.filter(
                    target_type="account", target_id=str(account_id), action=AuditAction.PASSWORD_CHANGED
                ).count()
            except ApiError as refused:
                outcome["result"] = str(refused.code)
            raise _RolledBack
    except _RolledBack:
        pass
    except Exception as exc:  # noqa: BLE001  (reported to the test)
        outcome["result"] = repr(exc)
    finally:
        connections.close_all()


@pytest.fixture
def probe():
    """A committed account with two committed sessions; removed afterwards."""
    observer = connect_guarded(**_params(), autocommit=True)
    holder = connect_guarded(**_params())
    for conn in (observer, holder):
        conn.execute("SET lock_timeout = '10s'")
    holder.commit()
    email = f"race-change-{uuid.uuid4().hex[:10]}@example.com"
    account_id = observer.execute(INSERT_ACCOUNT, [make_password(OLD), email]).fetchone()[0]
    for _ in range(2):
        observer.execute(INSERT_SESSION, [uuid.uuid4().hex, account_id])
    try:
        yield observer, holder, account_id
    finally:
        holder.rollback()
        observer.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [account_id])
        observer.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])
        holder.close()
        observer.close()


@pytest.mark.srs("FR-RBAC-14s", "NFR-SEC-2", scope="infrastructure")
def test_a_change_checked_against_a_password_that_a_concurrent_reset_replaced_is_refused(probe):
    observer, holder, account_id = probe
    holder.execute(
        "SELECT id FROM accounts_account WHERE id = %s FOR UPDATE", [account_id]
    )  # a reset in flight
    outcome: dict = {}
    thread = threading.Thread(target=_change_and_roll_back, args=(account_id, OLD, outcome))
    thread.start()
    assert _wait_until_blocked(observer), f"the change did not wait for the account row lock: {outcome}"
    holder.execute(
        "UPDATE accounts_account SET password = %s WHERE id = %s", [make_password(RESET_BY_OWNER), account_id]
    )
    holder.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [account_id])
    holder.commit()  # the reset commits first
    thread.join(15)
    assert outcome.get("result") == "INVALID_CREDENTIALS", outcome  # `current` is checked under the lock
    stored = observer.execute("SELECT password FROM accounts_account WHERE id = %s", [account_id]).fetchone()[
        0
    ]
    assert check_password(RESET_BY_OWNER, stored) and not check_password(NEW, stored)  # nothing overwritten
    audits = observer.execute(
        "SELECT count(*) FROM audit_auditlog WHERE target_type = 'account' AND target_id = %s",
        [str(account_id)],
    )
    assert audits.fetchone()[0] == 0  # nothing committed by the refused change


def test_a_change_that_wins_the_lock_ends_every_session_and_writes_one_record(probe):
    observer, holder, account_id = probe
    holder.execute("SELECT id FROM accounts_account WHERE id = %s FOR UPDATE", [account_id])
    outcome: dict = {}
    thread = threading.Thread(target=_change_and_roll_back, args=(account_id, OLD, outcome))
    thread.start()
    assert _wait_until_blocked(observer), f"the change did not wait for the account row lock: {outcome}"
    holder.rollback()  # the competing writer gives up without changing anything
    thread.join(15)
    assert outcome == {"loaded": True, "result": "changed", "sessions_left": 0, "changed_records": 1}
    stored = observer.execute("SELECT password FROM accounts_account WHERE id = %s", [account_id]).fetchone()[
        0
    ]
    assert check_password(OLD, stored)  # rolled back on purpose: the committed state is untouched
    sessions = observer.execute(
        "SELECT count(*) FROM accounts_accountsession WHERE account_id = %s", [account_id]
    )
    assert sessions.fetchone()[0] == 2
