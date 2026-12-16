"""The SideQuest side of the merged lock order (plan A.3 SQ-L, A.9 SQ-12, IC-4; `events.locks` is the 4.3
side).

    G0 the shared day lock (IC-4: the last advisory family) | G1 accounts, actor and participant together,
    ascending (`events.scope.lock_actor(..., also=[...])`) | G8g the SideQuest event's gate | G12 in this
    order:
    the `ConfigCounter` row, the session row, the registration row, the participant's `ParticipantLimitLock`
    row, the terminal row.

A business row is never locked before an account. The immutable columns (`participant`, `festival_day`,
`event`) are read without a lock to know what to lock. Every function needs an open transaction.
"""

from __future__ import annotations

from django.db import connection

from apps.events import locks as event_locks
from apps.events.locks import KEY_SHARE, NO_KEY_UPDATE, SHARE, UPDATE, advisory_key  # noqa: F401

from .models import ConfigCounter, LabSession, ParticipantLimitLock, Terminal

DAY_KEY_PREFIX = "techfiesta.sidequest.day:"


def day_key(day: int) -> int:
    return advisory_key(f"{DAY_KEY_PREFIX}{day}")


def day_lock(day: int, *, shared: bool, wait: bool = True) -> bool:
    """G0, the last advisory family (IC-4): transaction-scoped `pg_advisory_xact_lock_shared` (every service
    that creates or changes an attempt of the day) or `pg_advisory_xact_lock` (settlement, 4.8d).
    `wait=False` uses the `try` form and returns whether the lock was granted."""
    if not connection.in_atomic_block:
        raise RuntimeError("The day lock must be taken inside a transaction.")
    with connection.cursor() as cursor:
        if wait:
            name = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
            cursor.execute(f"SELECT {name}(%s)", [day_key(day)])
            return True
        name = "pg_try_advisory_xact_lock_shared" if shared else "pg_try_advisory_xact_lock"
        cursor.execute(f"SELECT {name}(%s)", [day_key(day)])
        return bool(cursor.fetchone()[0])


def lock_counter(mode: str) -> ConfigCounter:
    """G12, first: the one configuration version head. Read after the lock, in a new statement."""
    event_locks.lock_rows(ConfigCounter, [1], mode)
    return ConfigCounter.objects.get(pk=1)


def lock_session(session_id: int, mode: str) -> LabSession | None:
    if not event_locks.lock_rows(LabSession, [session_id], mode):
        return None
    return LabSession.objects.get(pk=session_id)


def lock_registration(registration_id: int, mode: str = SHARE) -> bool:
    from apps.registrations.models import Registration

    return bool(event_locks.lock_rows(Registration, [registration_id], mode))


def lock_participant_limit(participant_id: int) -> None:
    """SQ-6: create the participant's mutex row if absent (`ON CONFLICT DO NOTHING`), then take it `FOR
    UPDATE`. It serialises every limit check for the participant, across dimensions, activities and days."""
    ensure_limit_row(participant_id)
    event_locks.lock_rows(ParticipantLimitLock, [participant_id], UPDATE, column="participant_id")


def ensure_limit_row(participant_id: int) -> None:
    table = connection.ops.quote_name(ParticipantLimitLock._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {table} (participant_id) VALUES (%s) ON CONFLICT DO NOTHING",  # noqa: S608
            [participant_id],
        )


def lock_terminal(terminal_id: int, mode: str = NO_KEY_UPDATE) -> Terminal | None:
    if not event_locks.lock_rows(Terminal, [terminal_id], mode):
        return None
    return Terminal.objects.get(pk=terminal_id)


def lock_flag_share(flag_id: int):
    """Read an append-only ProctorFlag under the caller's exclusive Attempt `FOR NO KEY UPDATE` lock.
    Avoids `SELECT ... FOR SHARE/UPDATE` because PostgreSQL requires `UPDATE` privilege for all row
    locking clauses, whereas `sidequest_proctorflag` revokes `UPDATE` from runtime roles."""
    from .models import ProctorFlag

    return ProctorFlag.objects.get(pk=flag_id)


def lock_open_flags_share(attempt_id: int) -> list:
    """Read open ProctorFlag rows ascending under the caller's exclusive Attempt `FOR NO KEY UPDATE`
    lock (no `FOR SHARE/UPDATE` so `techfiesta_app`'s `REVOKE UPDATE` remains intact)."""
    from .models import ProctorFlag

    return list(ProctorFlag.objects.filter(attempt_id=attempt_id, resolution__isnull=True).order_by("id"))


def lock_leaderboard_configs(config_ids: list[int], mode: str = SHARE) -> list[int]:
    """Lock leaderboard configs in ascending id order (LB-06: taken after `engine.lock`)."""
    if not config_ids:
        return []
    if mode not in event_locks.MODES:
        raise ValueError(f"Unsupported lock mode: {mode!r}")
    ordered = sorted(set(config_ids))
    sql = f"SELECT id FROM sidequest_leaderboardconfig WHERE id = ANY(%s) ORDER BY id {mode}"  # noqa: S608
    with connection.cursor() as cursor:
        cursor.execute(sql, [ordered])
        return [row[0] for row in cursor.fetchall()]
