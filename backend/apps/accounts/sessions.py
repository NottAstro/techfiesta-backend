"""Ending sessions (NFR-SEC-2, NFR-SEC-2a, NFR-SEC-3; TB-10, TB-51; SD-23, SD-27; I-14).

Every way a session ends deletes its row, so a cookie replayed afterwards is rejected (NFR-SEC-2a). None of
these helpers writes an audit record: the business action that ends the sessions (password change, forced
reset, role change, suspension, logout, ...) is audited by its own service (SD-27, FR-AUD-1).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.contrib.auth import logout

from .models import AccountSession
from .session_store import session_kind_for, update_live_session

kind_for = session_kind_for  # STAFF or PARTICIPANT, from the account's role


def invalidate_account_sessions(account, *, except_key: str | None = None) -> int:
    """Delete every session of `account` (one DELETE), keeping only `except_key` if it is one of them.

    Returns the number of sessions ended. Runs inside the caller's transaction, so the sessions end exactly
    when the business change that requires it commits (NFR-SEC-2, FR-RBAC-14t).
    """
    sessions = AccountSession.objects.filter(account_id=account.pk)
    if except_key:
        sessions = sessions.exclude(session_key=except_key)
    deleted, _ = sessions.delete()
    return deleted


def end_current_session(request) -> None:
    """Sign out: delete this request's session only; the account's other sessions are untouched."""
    logout(request)  # flushes (deletes) the current session row and makes request.user anonymous


def record_activity(session_key: str, *, now: datetime, timeout: timedelta) -> bool:
    """Record activity at `now` on a live session and decide, atomically, whether it is live (SD-23, SD-32).

    `now` is the request's arrival time, taken on the server; no client timestamp is ever used. One
    conditional UPDATE on the one session row is both the activity write and the authoritative expiry check:

        UPDATE accounts_accountsession
           SET last_activity_at = GREATEST(last_activity_at, now),
               expire_date      = GREATEST(last_activity_at, now) + timeout
         WHERE session_key = key
           AND expire_date > now                    -- not past its recorded expiry
           AND last_activity_at > now - timeout     -- not idle for the full timeout at `now`

    - Boundary: live iff `now - last_activity_at < timeout`; at exactly the deadline the session has expired.
    - Forward-only: GREATEST keeps a newer instant already written by a concurrent request, so an older
      request finishing later never moves `last_activity_at` backwards; both columns are computed from the
      same pre-update values, so `expire_date` stays `last_activity_at + timeout`.
    - Never revives: an UPDATE cannot create a row, so a deleted session stays deleted; and a session that
      was already expired at `now` matches no row, so it is never extended.
    - Races: PostgreSQL re-checks the WHERE clause against the newest committed row after any lock wait, so
      the outcome is decided by the state the update actually meets (see the Task 3 plan, §3).

    Returns True when the session is live (and its activity recorded), False when it had expired or is gone.
    The statement itself is `session_store.update_live_session`, shared with the session store's own saves.
    """
    return update_live_session(session_key, now=now, timeout=timeout)
