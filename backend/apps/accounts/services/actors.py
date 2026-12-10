"""Re-reading the acting account under the operation's locks (AUD-30; modelled on `access/services.py`).

A request authenticates its actor early; the operation that follows may queue behind the active-Admin lock or
a row lock while another transaction demotes, suspends or restricts that actor. Authority is therefore judged
on the actor **as stored now**, read after the operation's first lock was granted, never on the instance
loaded at the start of the request. The re-read actor (not the request-start instance) is also what the
scope checks and the audit `actor_role` use, so a record never names a role the actor no longer held.
"""

from __future__ import annotations

from collections.abc import Collection

from django.db import connection

from apps.core.errors import ApiError, ErrorCode

from ..models import Account, AccountState, SecurityState

FORBIDDEN_MESSAGE = "Your account may not do this."


def lock_actor_and_target(actor_id: int, target_id: int) -> None:
    """Lock the actor (FOR SHARE) and the target (FOR UPDATE) rows in ascending primary-key order, as
    `access/services.py` does, so two operations naming the same pair of rows cannot deadlock each other.
    A row that does not exist is simply not locked. Must run inside a transaction."""
    if not connection.in_atomic_block:
        raise RuntimeError("The actor and target locks must be taken inside a transaction.")
    table = connection.ops.quote_name(Account._meta.db_table)
    column = connection.ops.quote_name(Account._meta.pk.column)
    with connection.cursor() as cursor:
        for pk in sorted({actor_id, target_id}):
            mode = "FOR UPDATE" if pk == target_id else "FOR SHARE"
            cursor.execute(f"SELECT 1 FROM {table} WHERE {column} = %s {mode}", [pk])  # noqa: S608


def current_actor(actor_id: int, *, roles: Collection[str], lock: str | None = None) -> Account:
    """The acting account as stored now, or 403 `FORBIDDEN` unless it is `ACTIVE`, has security state `NONE`
    and holds one of `roles` (AUD-30). `lock="share"` takes the row FOR SHARE first (a transaction must be
    open); the read is always a fresh statement after any lock was granted."""
    if lock == "share":
        if not connection.in_atomic_block:
            raise RuntimeError("The actor lock must be taken inside a transaction.")
        table = connection.ops.quote_name(Account._meta.db_table)
        column = connection.ops.quote_name(Account._meta.pk.column)
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT 1 FROM {table} WHERE {column} = %s FOR SHARE", [actor_id])  # noqa: S608
    elif lock is not None:
        raise ValueError("lock must be None or 'share'.")
    actor = Account.objects.filter(pk=actor_id).first()
    if (
        actor is None
        or actor.state != AccountState.ACTIVE
        or actor.security_state != SecurityState.NONE
        or actor.role not in roles
    ):
        raise ApiError(ErrorCode.FORBIDDEN, FORBIDDEN_MESSAGE, status=403)
    return actor
