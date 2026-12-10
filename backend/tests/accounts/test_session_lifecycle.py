"""Session invalidation, logout and inactivity expiry (Phase 2 Task 3, checkpoint T3-B).

NFR-SEC-2 (inactivity expiry, server-side invalidation), NFR-SEC-2a (destructive; a replayed cookie is
rejected), NFR-SEC-3 (explicit sign-out; staff and participant timeouts enforced independently); SD-23
(sliding expiry), SD-27 (the helpers write no audit record), SD-32 (activity recorded on every request, exact
timeout, forward-only), I-14 (expiry deletes the row; a timeout change applies at once). Sign-in goes through
the real middleware (`tests.accounts.session_probe_urls`).

Concurrency tests run their work on separate threads, so each has its own autocommit connection, as in
production; inside a test's own transaction a row lock would be held until the test ends.
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.base import UpdateError
from django.db import connection, connections, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Account, AccountSession, AccountState, ParticipantType, Role, SessionKind
from apps.accounts.session_store import SessionStore, inactivity_timeout
from apps.accounts.sessions import invalidate_account_sessions, kind_for, record_activity
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from tests.db_guard import connect_guarded

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.accounts.session_probe_urls")]

COOKIE = settings.SESSION_COOKIE_NAME
_uids = iter(range(1, 10_000))


def _participant(email: str = "participant@example.com") -> Account:
    return Account.objects.create_account(
        email,
        password="correct horse battery staple",
        full_name="Test Participant",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.NMIMS,
        state=AccountState.ACTIVE,
        unique_user_id=f"TF26-{next(_uids):08d}",
    )


def _staff(email: str = "admin@example.com", role: str = Role.ADMIN) -> Account:
    return Account.objects.create_account(
        email,
        password="correct horse battery staple",
        full_name="Test Staff",
        role=role,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


def _sign_in(account: Account) -> tuple[Client, str]:
    client = Client()
    assert client.post("/probe/sign-in", {"account": account.pk}).status_code == 200
    return client, client.cookies[COOKIE].value


def _whoami(client: Client):
    return client.get("/probe/whoami").json()["account"]


def _replay(cookie_value: str) -> Client:
    client = Client()
    client.cookies[COOKIE] = cookie_value  # replayed verbatim from a saved request
    return client


def _idle(key: str, minutes: float) -> None:
    """Make a session look idle for `minutes`, keeping SD-23's invariant (expiry = activity + its timeout)."""
    row = AccountSession.objects.get(session_key=key)
    last = timezone.now() - timedelta(minutes=minutes)
    AccountSession.objects.filter(session_key=key).update(
        last_activity_at=last, expire_date=last + inactivity_timeout(row.kind)
    )


def _audit_ids() -> set:
    return set(AuditLog.objects.values_list("pk", flat=True))


# --- invalidate_account_sessions (NFR-SEC-2, NFR-SEC-2a, SD-27) --------------------------------------------


@pytest.mark.srs("NFR-SEC-2a", "AT-ACC-54", scope="infrastructure")
def test_an_invalidated_session_is_rejected_when_its_cookie_is_replayed_verbatim():
    # Service-level evidence, at infrastructure scope (owner's T3-B review). The full AT-ACC-54 test is in
    # tests/security/test_api_authentication.py (T3-C): the replay is answered 401 by a protected endpoint.
    account = _staff()
    client, saved_cookie = _sign_in(account)
    assert _whoami(_replay(saved_cookie)) == account.pk  # the saved request works while the session lives

    assert invalidate_account_sessions(account) == 1  # server-side invalidation through the real service

    replay = _replay(saved_cookie)
    assert _whoami(replay) is None  # rejected: the replayed cookie no longer authenticates
    assert _whoami(client) is None  # the original browser is signed out too
    assert not AccountSession.objects.filter(session_key=saved_cookie).exists()  # deleted, not hidden


@pytest.mark.srs("NFR-SEC-2", "NFR-SEC-2a", scope="infrastructure")
def test_invalidation_deletes_every_session_of_that_account_and_no_other():
    target, bystander = _staff(), _participant()
    target_sessions = [_sign_in(target)[1] for _ in range(3)]
    bystander_client, bystander_key = _sign_in(bystander)

    assert invalidate_account_sessions(target) == 3

    assert not AccountSession.objects.filter(session_key__in=target_sessions).exists()
    assert list(AccountSession.objects.values_list("session_key", flat=True)) == [bystander_key]
    assert _whoami(bystander_client) == bystander.pk


def test_except_key_preserves_only_the_named_session_of_that_account():
    target, bystander = _staff(), _participant()
    kept_client, kept = _sign_in(target)
    _, dropped = _sign_in(target)
    _, bystander_key = _sign_in(bystander)

    assert invalidate_account_sessions(target, except_key=kept) == 1

    remaining = set(AccountSession.objects.values_list("session_key", flat=True))
    assert remaining == {kept, bystander_key}
    assert dropped not in remaining
    assert _whoami(kept_client) == target.pk


def test_except_key_of_another_account_or_an_unknown_key_preserves_nothing_of_the_target():
    target, bystander = _staff(), _participant()
    _, first = _sign_in(target)
    _, second = _sign_in(target)
    _, bystander_key = _sign_in(bystander)

    assert invalidate_account_sessions(target, except_key=bystander_key) == 2
    assert set(AccountSession.objects.values_list("session_key", flat=True)) == {bystander_key}

    _, again = _sign_in(target)
    assert invalidate_account_sessions(target, except_key="no-such-session") == 1
    assert set(AccountSession.objects.values_list("session_key", flat=True)) == {bystander_key}


def test_invalidation_is_one_delete_statement_and_writes_no_audit_record():
    account = _staff()
    _sign_in(account)
    _sign_in(account)
    before = _audit_ids()
    with CaptureQueriesContext(connection) as queries:
        invalidate_account_sessions(account)
    statements = [q["sql"] for q in queries.captured_queries]
    assert len(statements) == 1 and statements[0].startswith('DELETE FROM "accounts_accountsession"')
    assert _audit_ids() == before  # SD-27: the triggering business action is audited, not this helper


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_invalidation_and_activity_run_as_the_restricted_runtime_role(as_runtime_role):
    account = _staff()
    _, key = _sign_in(account)
    with as_runtime_role():
        assert record_activity(key, now=timezone.now(), timeout=timedelta(minutes=30)) is True
        assert invalidate_account_sessions(account) == 1
        assert not AccountSession.objects.exists()


# --- end_current_session (NFR-SEC-3 explicit sign-out) -----------------------------------------------------


@pytest.mark.srs("NFR-SEC-3", "NFR-SEC-2", scope="infrastructure")
def test_signing_out_ends_only_the_current_session():
    account = _staff()
    leaving, leaving_key = _sign_in(account)
    staying, staying_key = _sign_in(account)  # the same account on a second device
    before = _audit_ids()

    response = leaving.get("/probe/sign-out")

    assert response.status_code == 200
    assert response.cookies[COOKIE].value == ""  # the browser is told to drop its cookie
    assert list(AccountSession.objects.values_list("session_key", flat=True)) == [staying_key]
    assert _whoami(_replay(leaving_key)) is None  # the old cookie cannot be replayed
    assert _whoami(staying) == account.pk
    assert _audit_ids() == before  # SD-27: the logout endpoint (Task 7) audits, not this helper


def test_end_current_session_without_a_session_is_harmless():
    response = Client().get("/probe/sign-out")
    assert response.status_code == 200
    assert not AccountSession.objects.exists()


# --- kind_for ----------------------------------------------------------------------------------------------


def test_kind_for_maps_participants_and_every_staff_role():
    assert kind_for(_participant()) == SessionKind.PARTICIPANT
    for index, role in enumerate(
        [
            Role.ADMIN,
            Role.COIN_MANAGER,
            Role.SIDEQUEST_MANAGER,
            Role.EVENT_COORDINATOR,
            Role.VOLUNTEER,
            Role.VENDOR,
        ]
    ):
        assert kind_for(_staff(f"staff{index}@example.com", role=role)) == SessionKind.STAFF


# --- Inactivity (NFR-SEC-2, NFR-SEC-3, SD-23, I-14) ---------------------------------------------------------


@pytest.mark.srs("NFR-SEC-3", "NFR-SEC-2", scope="infrastructure")
def test_staff_and_participant_timeouts_are_enforced_independently():
    staff_settings = PlatformSettings.objects.get()
    idle = staff_settings.session_inactivity_staff_minutes + 1  # past staff, well within participant
    assert idle < staff_settings.session_inactivity_participant_minutes
    staff_client, staff_key = _sign_in(_staff())
    participant = _participant()
    participant_client, participant_key = _sign_in(participant)
    _idle(staff_key, idle)
    _idle(participant_key, idle)

    assert _whoami(staff_client) is None
    assert _whoami(participant_client) == participant.pk
    assert list(AccountSession.objects.values_list("session_key", flat=True)) == [participant_key]


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_a_participant_session_expires_after_the_participant_timeout_and_is_deleted():
    client, key = _sign_in(_participant())
    _idle(key, PlatformSettings.objects.get().session_inactivity_participant_minutes + 1)
    response = client.get("/probe/whoami")
    assert response.json()["account"] is None
    assert response.cookies[COOKIE].value == ""
    assert not AccountSession.objects.exists()  # I-14: expiry deletes the row on its next use
    assert _whoami(_replay(key)) is None


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_a_shortened_timeout_applies_on_the_very_next_request():
    client, key = _sign_in(_staff())
    _idle(key, 10)  # recorded expiry is still 20 minutes away under the 30-minute staff timeout
    assert AccountSession.objects.get().expire_date > timezone.now()
    PlatformSettings.objects.update(session_inactivity_staff_minutes=5)  # Admin shortens the timeout

    assert _whoami(client) is None
    assert not AccountSession.objects.exists()


def test_a_lengthened_timeout_never_revives_a_session_past_its_recorded_expiry():
    client, key = _sign_in(_staff())
    _idle(key, 45)  # expired under the 30-minute timeout recorded at its last activity
    PlatformSettings.objects.update(session_inactivity_staff_minutes=60)

    assert _whoami(client) is None
    assert not AccountSession.objects.exists()


def _shift_back(key: str, delta: timedelta) -> None:
    """Simulate `delta` of silence by moving the recorded instants back, keeping SD-23 consistency."""
    row = AccountSession.objects.get(session_key=key)
    AccountSession.objects.filter(session_key=key).update(
        last_activity_at=row.last_activity_at - delta, expire_date=row.expire_date - delta
    )


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_every_signed_in_request_records_its_activity_with_expiry_in_step():
    client, key = _sign_in(_participant())
    timeout = inactivity_timeout(SessionKind.PARTICIPANT)
    created_at = AccountSession.objects.get().created_at
    for _ in range(3):  # SD-32: no write throttle, however close together the requests are
        _shift_back(key, timedelta(seconds=1))  # last activity 1 s old: safe at any clock resolution
        previous = AccountSession.objects.get()
        before = timezone.now()
        assert _whoami(client) is not None
        current = AccountSession.objects.get()
        assert current.last_activity_at >= before  # recorded at this request's arrival
        assert current.last_activity_at > previous.last_activity_at
        assert current.expire_date - current.last_activity_at == timeout  # SD-23: one instant, one statement
        assert current.created_at == created_at


def test_a_signed_in_request_costs_one_session_read_and_one_conditional_update():
    client, _ = _sign_in(_staff())
    with CaptureQueriesContext(connection) as queries:
        assert _whoami(client) is not None
    session_sql = [q["sql"] for q in queries.captured_queries if "accounts_accountsession" in q["sql"]]
    assert [sql.split()[0] for sql in session_sql] == ["SELECT", "UPDATE"]
    assert "GREATEST" in session_sql[1]


@pytest.mark.srs("NFR-SEC-2", "NFR-SEC-3", scope="infrastructure")
def test_activity_one_second_before_the_deadline_keeps_the_session_and_advances_its_expiry():
    client, key = _sign_in(_staff())
    timeout = inactivity_timeout(SessionKind.STAFF)
    _idle(key, (timeout - timedelta(seconds=1)).total_seconds() / 60)
    before = timezone.now()

    assert _whoami(client) is not None

    row = AccountSession.objects.get()
    assert row.last_activity_at >= before
    assert row.expire_date == row.last_activity_at + timeout  # a full timeout from this request


@pytest.mark.srs("NFR-SEC-2", "NFR-SEC-3", scope="infrastructure")
def test_activity_one_second_after_the_deadline_finds_the_session_expired_for_good():
    client, key = _sign_in(_staff())
    timeout = inactivity_timeout(SessionKind.STAFF)
    _idle(key, (timeout + timedelta(seconds=1)).total_seconds() / 60)

    response = client.get("/probe/whoami")

    assert response.json()["account"] is None
    assert response.cookies[COOKIE].value == ""
    assert not AccountSession.objects.exists()  # deleted on this request
    assert _whoami(_replay(key)) is None  # and never revived


def test_the_reported_worst_case_no_longer_expires_early():
    # A write, a request 30 s later, then timeout - 30 s of silence: true idle is under the timeout.
    client, key = _sign_in(_staff())
    timeout = inactivity_timeout(SessionKind.STAFF)
    _idle(key, 0.5)  # the previous write was 30 s ago
    assert _whoami(client) is not None  # this request is recorded (it was skipped under the old throttle)
    _shift_back(key, timeout - timedelta(seconds=30))

    assert _whoami(client) is not None  # still signed in: idle is timeout - 30 s
    assert AccountSession.objects.filter(session_key=key).exists()


def test_the_deadline_is_exact_and_judged_at_the_request_arrival_time():
    account = _staff()
    _, key = _sign_in(account)
    timeout = timedelta(minutes=30)
    last = timezone.now() - timedelta(hours=1)  # a fixed reference, well in the past
    AccountSession.objects.filter(session_key=key).update(last_activity_at=last, expire_date=last + timeout)

    # Arrived 1 µs before the deadline, reaching the database only now (an hour later): still live.
    arrival = last + timeout - timedelta(microseconds=1)
    assert record_activity(key, now=arrival, timeout=timeout) is True
    row = AccountSession.objects.get()
    assert (row.last_activity_at, row.expire_date) == (arrival, arrival + timeout)

    # Exactly at the deadline the session has expired: live iff idle < timeout.
    AccountSession.objects.filter(session_key=key).update(last_activity_at=last, expire_date=last + timeout)
    assert record_activity(key, now=last + timeout, timeout=timeout) is False
    assert record_activity(key, now=last + timeout + timedelta(seconds=1), timeout=timeout) is False
    row = AccountSession.objects.get()
    assert (row.last_activity_at, row.expire_date) == (last, last + timeout)  # never extended

    # The idle condition decides even when the recorded expiry is later, e.g. after an Admin shortened the
    # timeout: still exact at the (new) deadline.
    AccountSession.objects.filter(session_key=key).update(expire_date=last + 2 * timeout)
    assert record_activity(key, now=last + timeout, timeout=timeout) is False
    assert record_activity(key, now=last + timeout - timedelta(microseconds=1), timeout=timeout) is True


def test_an_older_request_never_moves_activity_backwards():
    _, key = _sign_in(_staff())
    timeout = timedelta(minutes=30)
    newer = timezone.now()
    assert record_activity(key, now=newer, timeout=timeout) is True
    assert record_activity(key, now=newer - timedelta(seconds=5), timeout=timeout) is True  # still live
    row = AccountSession.objects.get()
    assert (row.last_activity_at, row.expire_date) == (newer, newer + timeout)


def test_saving_session_data_never_moves_activity_backwards():
    # A request that arrived earlier but saves its session data later (e.g. at login) uses the same
    # conditional, forward-only statement as activity: the newer instant stands, and the data is saved.
    _, key = _sign_in(_staff())
    timeout = inactivity_timeout(SessionKind.STAFF)
    newer = timezone.now()
    AccountSession.objects.filter(session_key=key).update(last_activity_at=newer, expire_date=newer + timeout)
    earlier_request = SessionStore(key)
    earlier_request.reference_time = newer - timedelta(seconds=5)
    earlier_request["touches"] = 1
    earlier_request.save()
    row = AccountSession.objects.get()
    assert (row.last_activity_at, row.expire_date) == (newer, newer + timeout)
    assert SessionStore(key)["touches"] == 1


def test_saving_session_data_never_revives_a_session_expired_at_the_request_arrival():
    _, key = _sign_in(_staff())
    timeout = inactivity_timeout(SessionKind.STAFF)
    arrived = timezone.now()
    last = arrived - timeout  # idle for exactly the timeout at arrival; recorded expiry still later
    AccountSession.objects.filter(session_key=key).update(
        last_activity_at=last, expire_date=arrived + timedelta(minutes=5)
    )
    request = SessionStore(key)
    request.reference_time = arrived
    request["touches"] = 1
    with pytest.raises(UpdateError):
        request.save()
    row = AccountSession.objects.get()
    assert (row.last_activity_at, row.expire_date) == (last, arrived + timedelta(minutes=5))  # untouched


def test_the_session_loads_as_of_the_request_arrival_time():
    _, key = _sign_in(_staff())
    deadline = timezone.now() - timedelta(seconds=1)  # the recorded expiry has just passed on the wall clock
    AccountSession.objects.filter(session_key=key).update(expire_date=deadline)
    late = SessionStore(key)
    assert late.get(SESSION_KEY) is None  # judged now: expired
    arrived_in_time = SessionStore(key)
    arrived_in_time.reference_time = deadline - timedelta(seconds=1)
    assert arrived_in_time.get(SESSION_KEY) is not None  # judged at its arrival: live


def test_activity_never_extends_or_recreates_an_expired_or_deleted_session():
    account = _staff()
    _, key = _sign_in(account)
    now = timezone.now()
    AccountSession.objects.filter(session_key=key).update(expire_date=now - timedelta(seconds=1))
    assert record_activity(key, now=now, timeout=timedelta(minutes=30)) is False
    assert AccountSession.objects.get().expire_date < now  # not extended

    invalidate_account_sessions(account)
    assert record_activity(key, now=now, timeout=timedelta(minutes=30)) is False
    assert not AccountSession.objects.exists()  # not re-created


def test_anonymous_requests_cost_no_session_queries():
    with CaptureQueriesContext(connection) as queries:
        assert _whoami(Client()) is None
    assert not [q for q in queries.captured_queries if "accounts_accountsession" in q["sql"]]


# --- Two independent connections (T2: an invalidated session is never revived) -----------------------------


def _connection_params() -> dict:
    db = connection.settings_dict
    return {
        "host": db["HOST"],
        "port": db["PORT"],
        "dbname": db["NAME"],
        "user": db["USER"],
        "password": db["PASSWORD"],
    }


def _committed_staff_session(setup) -> tuple[int, str]:
    """A probe account and a live session, committed, so a second connection can see and delete them."""
    account_id = setup.execute(
        "INSERT INTO accounts_account (password, role, participant_type, state, full_name, email, mobile,"
        " institution_name, city, programme, year_of_study, security_state, approval_reason, created_at,"
        " updated_at, consent_version, id_document_ref)"
        " VALUES ('!', 'ADMIN', 'STAFF', 'ACTIVE', 'Race Probe', %s, '', '', '', '', '', 'NONE', '', now(),"
        " now(), '', '') RETURNING id",
        [f"race-{uuid.uuid4().hex[:12]}@example.com"],
    ).fetchone()[0]
    account = Account.objects.get(pk=account_id)  # visible to the test connection: it is committed
    key = SessionStore()._get_new_session_key()
    data = SessionStore().encode(
        {
            SESSION_KEY: str(account_id),
            BACKEND_SESSION_KEY: "django.contrib.auth.backends.ModelBackend",
            HASH_SESSION_KEY: account.get_session_auth_hash(),
        }
    )
    setup.execute(  # recent activity, so the request below takes no row lock before the other connection
        "INSERT INTO accounts_accountsession (session_key, session_data, expire_date, account_id, kind,"
        " created_at, last_activity_at)"
        " VALUES (%s, %s, now() + interval '30 minutes', %s, 'STAFF', now(), now())",
        [key, data, account_id],
    )
    return account_id, key


def _in_thread(work):
    """Start `work` on its own thread, hence its own autocommit database connection (as in production)."""
    outcome: dict = {}

    def run():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")  # fail fast rather than hang
            outcome["value"] = work()
        except Exception as exc:  # noqa: BLE001  (re-raised in the test thread by _join)
            outcome["error"] = exc
        finally:
            connections.close_all()  # this thread's connections only

    thread = threading.Thread(target=run)
    thread.start()
    return thread, outcome


def _join(thread, outcome):
    thread.join(timeout=20)
    assert not thread.is_alive(), "a worker thread did not finish"
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


def _holding_lock(work, holding: threading.Event, release: threading.Event):
    """Do `work` in a transaction and keep its row locks until released (an in-flight request)."""

    def run():
        with transaction.atomic():
            result = work()
            holding.set()
            assert release.wait(timeout=15)
        return result

    return run


def _contending(work, pid: dict):
    def run():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            pid["pid"] = cursor.fetchone()[0]
        return work()

    return run


def _wait_until_blocked(setup, pid: dict) -> None:
    for _ in range(300):
        if "pid" in pid:
            row = setup.execute(
                "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", [pid["pid"]]
            ).fetchone()
            if row and row[0] == "Lock":
                return
        time.sleep(0.05)
    pytest.fail("the second connection never blocked on the first one's row lock")


SET_ACTIVITY = (
    "UPDATE accounts_accountsession SET last_activity_at = %s, expire_date = %s WHERE session_key = %s"
)


def _session_row(setup, key: str):
    return setup.execute(
        "SELECT last_activity_at, expire_date FROM accounts_accountsession WHERE session_key = %s", [key]
    ).fetchone()


@pytest.mark.srs("NFR-SEC-2a", scope="infrastructure")
def test_a_session_invalidated_by_another_connection_mid_request_is_not_revived():
    with connect_guarded(**_connection_params(), autocommit=True) as setup:
        setup.execute("SET lock_timeout = '5s'")
        account_id, key = _committed_staff_session(setup)
        try:
            assert _join(*_in_thread(lambda: _whoami(_replay(key)))) == account_id  # live

            def racing_request():
                response = _replay(key).get("/probe/invalidate-elsewhere-then-touch")
                return response.status_code, response.json()["code"]

            assert _join(*_in_thread(racing_request)) == (400, "VALIDATION_FAILED")  # SessionInterrupted
            assert _session_row(setup, key) is None  # the invalidation stands: nothing re-created the row
            assert _join(*_in_thread(lambda: _whoami(_replay(key)))) is None
        finally:
            setup.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [account_id])
            setup.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])


def test_concurrent_activity_completing_out_of_order_never_moves_backwards():
    timeout = timedelta(minutes=30)
    newer = timezone.now()
    older = newer - timedelta(seconds=5)  # arrived first, reaches the row last
    with connect_guarded(**_connection_params(), autocommit=True) as setup:
        account_id, key = _committed_staff_session(setup)
        # Pin the starting activity before both requests (the insert used the database clock).
        start = newer - timedelta(minutes=10)
        setup.execute(SET_ACTIVITY, [start, start + timeout, key])
        try:
            holding, release, pid = threading.Event(), threading.Event(), {}
            first = _in_thread(
                _holding_lock(lambda: record_activity(key, now=newer, timeout=timeout), holding, release)
            )
            assert holding.wait(timeout=10)
            second = _in_thread(_contending(lambda: record_activity(key, now=older, timeout=timeout), pid))
            _wait_until_blocked(setup, pid)
            release.set()
            assert _join(*first) is True
            assert _join(*second) is True  # still live: the newer activity stands
            assert _session_row(setup, key) == (newer, newer + timeout)
        finally:
            setup.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [account_id])
            setup.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])


@pytest.mark.srs("NFR-SEC-2", "NFR-SEC-2a", scope="infrastructure")
def test_invalidation_racing_with_activity_never_restores_the_session():
    timeout = timedelta(minutes=30)
    with connect_guarded(**_connection_params(), autocommit=True) as setup:
        account_id, key = _committed_staff_session(setup)
        try:
            holding, release, pid = threading.Event(), threading.Event(), {}
            invalidation = _in_thread(
                _holding_lock(
                    lambda: invalidate_account_sessions(Account.objects.get(pk=account_id)), holding, release
                )
            )
            assert holding.wait(timeout=10)
            activity = _in_thread(
                _contending(lambda: record_activity(key, now=timezone.now(), timeout=timeout), pid)
            )
            _wait_until_blocked(setup, pid)  # the activity update is waiting on the invalidation's lock
            release.set()
            assert _join(*invalidation) == 1
            assert _join(*activity) is False  # it met a deleted row: nothing updated, nothing created
            assert _session_row(setup, key) is None
        finally:
            setup.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [account_id])
            setup.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_expiry_racing_with_activity_never_restores_the_expired_session():
    # Idle for exactly the timeout at `deadline`. A request arriving after the deadline ends the session; a
    # request that arrived just before it but reaches the row afterwards cannot bring it back (SD-32).
    timeout = timedelta(minutes=30)
    deadline = timezone.now()
    with connect_guarded(**_connection_params(), autocommit=True) as setup:
        account_id, key = _committed_staff_session(setup)
        # Idle for exactly the timeout at `deadline`; the recorded expiry is later (a just-shortened timeout).
        setup.execute(SET_ACTIVITY, [deadline - timeout, deadline + timedelta(minutes=5), key])
        try:

            def expiring_request():  # what the middleware does for a request arriving after the deadline
                expired = not record_activity(key, now=deadline + timedelta(seconds=1), timeout=timeout)
                AccountSession.objects.filter(session_key=key).delete()  # session.flush()
                return expired

            holding, release, pid = threading.Event(), threading.Event(), {}
            expiry = _in_thread(_holding_lock(expiring_request, holding, release))
            assert holding.wait(timeout=10)
            late_activity = _in_thread(
                _contending(
                    lambda: record_activity(key, now=deadline - timedelta(seconds=1), timeout=timeout), pid
                )
            )
            _wait_until_blocked(setup, pid)
            release.set()
            assert _join(*expiry) is True
            assert _join(*late_activity) is False  # deletion is final
            assert _session_row(setup, key) is None
        finally:
            setup.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [account_id])
            setup.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])


def test_activity_after_another_connection_invalidated_the_session_does_not_revive_it():
    with connect_guarded(**_connection_params(), autocommit=True) as setup:
        setup.execute("SET lock_timeout = '5s'")
        account_id, key = _committed_staff_session(setup)
        try:
            with connect_guarded(**_connection_params(), autocommit=True) as other:
                other.execute("DELETE FROM accounts_accountsession WHERE session_key = %s", [key])
            assert record_activity(key, now=timezone.now(), timeout=timedelta(minutes=30)) is False
            remaining = setup.execute(
                "SELECT count(*) FROM accounts_accountsession WHERE session_key = %s", [key]
            ).fetchone()[0]
            assert remaining == 0
        finally:
            setup.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [account_id])
            setup.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])
