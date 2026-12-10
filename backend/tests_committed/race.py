"""Helpers for two-connection races (Task 10 plan §9.4; Milestone A).

Two worker threads run **real service code**, each on its own connection and in its own transaction, and both
commit. Thread `first` is paused at a chosen point while it holds a lock; the observer connection (autocommit,
outside every transaction) checks what `second` is doing; `first` is then released.

- `race(monkeypatch, observer, first, second)`: `first` pauses right after taking the shared advisory
  active-Admin lock and `second` must be waiting on that same lock.
- `pause_race(monkeypatch, observer, first, second, owner=..., name=...)`: `first` pauses inside (or right
  before) a wrapped function while it holds its **row** lock; `second` must be blocked by `first`'s backend
  (`wait_event_type = 'Lock'` and `first`'s pid in `pg_blocking_pids`), or, with `second_blocks=False`, must
  finish on its own while `first` is still paused (a `SKIP LOCKED` or a non-conflicting operation).
- `committed(fn)`: run one callable on a fresh connection so its writes commit; an error in it is re-raised.

Every wait has a deadline (about 10 s) and a failure names what never happened and what each thread did.
"""

from __future__ import annotations

import functools
import io
import threading
import time
import traceback
import uuid

from django.core.management import CommandError, call_command
from django.db import connection, connections

from apps.accounts import admin_set
from apps.accounts.models import Account, Role, SecurityState
from apps.accounts.services.first_admin import FirstAdminRefused
from apps.core.errors import ApiError

KEY = admin_set.ADMIN_SET_LOCK_KEY & 0xFFFFFFFFFFFFFFFF
DEADLINE = 10  # seconds to wait for a thread to reach a point or for the observer to see a lock wait
JOIN = 20


def committed(fn):
    """Run `fn` on a fresh connection in a thread, outside the test's transaction, so its writes commit.

    An exception in `fn` is re-raised here with its original traceback; a hang is a `TimeoutError`."""
    box: dict = {}

    def run():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001  (re-raised in the caller)
            box["error"] = exc
        finally:
            connections.close_all()

    thread = threading.Thread(target=run, name="committed")
    thread.start()
    thread.join(30)
    if thread.is_alive():
        raise TimeoutError("a committed() callable did not finish within 30 seconds")
    if "error" in box:
        raise box["error"]
    return box["value"]


def new_staff(role: str, **state) -> int:
    """A committed staff account (pending password setup unless `state` says otherwise); its id."""

    def make():
        account = Account.objects.create_staff_account(
            f"race-{uuid.uuid4().hex[:10]}@example.com", full_name="Race", role=role
        )
        if state:  # direct setup on this throwaway database (not a service path under test)
            Account.objects.filter(pk=account.pk).update(**state)
        return account.pk

    return committed(make)


def active_admin() -> int:
    return new_staff(Role.ADMIN, security_state=SecurityState.NONE)


def audit_actions(pk: int) -> list[str]:
    """The audit actions recorded for one account, oldest first (scoped by target type and id)."""
    from apps.audit.models import AuditLog

    return list(
        AuditLog.objects.filter(target_type="account", target_id=str(pk))
        .order_by("id")
        .values_list("action", flat=True)
    )


def suspend(target_pk: int, actor_pk: int):
    """A callable suspending `target_pk` as `actor_pk`; it returns the suspended account's id."""
    from apps.accounts.services import staff_accounts

    return lambda: (
        staff_accounts.suspend(
            target_pk, reason="race", actor=Account.objects.get(pk=actor_pk), source_address=None
        ).pk
    )


def command(**options):
    """A callable running `create_first_admin` and returning its output."""

    def run():
        out = io.StringIO()
        call_command("create_first_admin", stdout=out, stderr=io.StringIO(), **options)
        return out.getvalue().strip()

    return run


# --- observing waits ---------------------------------------------------------------------------------------


def _waiting_on_the_lock(observer) -> bool:
    deadline = time.monotonic() + DEADLINE
    while time.monotonic() < deadline:
        waiting = observer.execute(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
            " AND classid::bigint = %s AND objid::bigint = %s",
            [KEY >> 32, KEY & 0xFFFFFFFF],
        ).fetchone()[0]
        if waiting:
            return True
        time.sleep(0.05)
    return False


def blocked_by(observer, pid: int) -> bool:
    """True once some backend of this database waits on a lock (any kind) that backend `pid` holds."""
    deadline = time.monotonic() + DEADLINE
    while time.monotonic() < deadline:
        waiting = observer.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
            " AND wait_event_type = 'Lock' AND %s = ANY(pg_blocking_pids(pid))",
            [pid],
        ).fetchone()[0]
        if waiting:
            return True
        time.sleep(0.05)
    return False


# --- running the two threads -------------------------------------------------------------------------------


class Pause:
    """A pause of thread `first`: `held` is set when it has stopped, `release` lets it go on."""

    def __init__(self) -> None:
        self.held = threading.Event()
        self.release = threading.Event()
        self.pid: int | None = None  # the backend of the paused thread's connection

    def stop(self) -> None:
        """Called in the paused thread: remember its backend, signal, and wait to be released."""
        if threading.current_thread().name != "first":
            return
        connection.ensure_connection()
        self.pid = connection.connection.info.backend_pid
        self.held.set()
        if not self.release.wait(JOIN):
            raise RuntimeError("the race was never released")


def _thread_worker(results: dict, name: str, fn):
    try:
        results[name] = ("ok", fn())
    except ApiError as refused:
        results[name] = ("refused", refused.status, str(refused.code))
        results[f"{name}_errors"] = refused.errors  # the field errors of the refusal
    except (CommandError, FirstAdminRefused) as refused:
        results[name] = ("refused", str(refused))
    except Exception as exc:  # noqa: BLE001  (reported to the test)
        results[name] = ("error", repr(exc))
        results[f"{name}_traceback"] = traceback.format_exc()
    finally:
        connections.close_all()


def _run(pause: Pause, first, second, *, second_waits, what: str) -> dict:
    """Start `first`, wait for its pause, start `second`, check how it waits, release, join both."""
    results: dict = {}
    one = threading.Thread(target=_thread_worker, args=(results, "first", first), name="first")
    two = threading.Thread(target=_thread_worker, args=(results, "second", second), name="second")
    problem = None
    try:
        one.start()
        if not pause.held.wait(DEADLINE):
            problem = f"the first operation never reached the pause ({what}): {results}"
        else:
            two.start()
            if second_waits is None:  # the second must finish while the first is still paused
                two.join(DEADLINE)
                if two.is_alive():
                    problem = f"the second operation did not finish while the first was paused ({what})"
            elif not second_waits():
                problem = f"the second operation was never seen waiting on the first's lock ({what})"
    finally:
        pause.release.set()
        one.join(JOIN)
        if two.ident is not None:
            two.join(JOIN)
    if problem:
        raise RuntimeError(f"{problem}; results so far: {results}")
    if one.is_alive() or two.is_alive():
        raise RuntimeError(f"a racing operation did not finish ({what}): {results}")
    for name in ("first", "second"):
        if results.get(name, ("missing",))[0] == "error":
            raise RuntimeError(
                f"the {name} operation failed ({what}): {results[name][1]}\n{results[f'{name}_traceback']}"
            )
    return results


def race(monkeypatch, observer, first, second) -> dict:
    """`first` takes the advisory lock and pauses; `second` must wait on that lock; then `first` commits."""
    pause = Pause()
    monkeypatch.setattr(admin_set, "after_lock", pause.stop)
    return _run(
        pause,
        first,
        second,
        second_waits=lambda: _waiting_on_the_lock(observer),
        what="advisory active-Admin lock",
    )


def pause_race(
    monkeypatch, observer, first, second, *, owner, name, before: bool = False, second_blocks: bool = True
) -> dict:
    """`first` pauses inside `owner.name` (a module function or a class method) while it holds its locks.

    The wrapped function runs first and the pause follows it (`before=True`: the pause precedes it). Only the
    thread named `first` pauses, and every call is passed through. With `second_blocks`, `second` must be seen
    blocked by `first`'s backend; otherwise `second` must finish on its own while `first` is still paused.
    """
    pause = Pause()
    original = getattr(owner, name)

    @functools.wraps(original)
    def wrapper(*args, **kwargs):
        if before:
            pause.stop()
        value = original(*args, **kwargs)
        if not before:
            pause.stop()
        return value

    monkeypatch.setattr(owner, name, wrapper)
    return _run(
        pause,
        first,
        second,
        second_waits=(lambda: blocked_by(observer, pause.pid)) if second_blocks else None,
        what=f"{getattr(owner, '__name__', owner)}.{name}",
    )
