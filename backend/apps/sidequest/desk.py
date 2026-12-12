"""The lab desk's shared first steps (plan A.3 SQ-L): G1 (the operator and the participant together,
ascending),
then the session row read under lock, and the operator's authority judged on the account as stored now and
the context built from that locked row (E-29, SQB-1, SQB-18). Used by lookup, check-in and the attempt
operations. Every function needs an open transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.access import selectors as access_selectors
from apps.access.selectors import LabSessionContext
from apps.accounts.models import Account
from apps.events.models import RegisterableEvent
from apps.events.scope import lock_actor

from . import clock, errors, locks, scope
from .eligibility import Refuse
from .models import LabDayWindow, LabSession, QuestActivity, SideQuestSettings


@dataclass
class Desk:
    me: Account
    event: RegisterableEvent
    activity: QuestActivity
    session: LabSession | None
    now: datetime
    window_minutes: int

    def require_open(self) -> None:
        """A closed session is refused from the session row itself (`SESSION_CLOSED`), so the SQB-18
        extension reaches only result upload and flagging, never lookup, check-in or start."""
        if self.session is not None and self.session.closed_at is not None:
            raise Refuse(errors.session_closed())

    @property
    def session_ref(self) -> str:
        return self.session.ref if self.session else ""

    @property
    def permission(self) -> str:
        """The authority the operator acted under (FR-RBAC-10 `actor_permission`)."""
        return "" if self.me.role in scope.DIRECT_ROLES else "PROCTOR"


def window_open(day: int | None, now: datetime) -> bool:
    """FR-SQ-4, 5: the lab is open at `now` (IST) inside the day's window. No row, no day: closed (SQ-4)."""
    if day is None:
        return False
    window = LabDayWindow.objects.filter(day_id=day).first()
    if window is None:
        return False
    local = now.astimezone(clock.IST).time()
    return window.opens_local <= local < window.closes_local


def begin(
    operator_id: int,
    context: LabSessionContext | access_selectors.EventContext,
    *,
    also: list[int] | None = None,
) -> Desk:
    """G1, then the session (or event) row under `FOR SHARE`, then the authority check (403 for none). The
    caller calls `require_open()` where the operation needs an open session."""
    me = lock_actor(operator_id, roles=scope.OPERATOR_ROLES, also=also or [])
    now = clock.instant()
    settings = SideQuestSettings.objects.get(pk=1)
    if isinstance(context, LabSessionContext):
        session = locks.lock_session(context.session_id, locks.SHARE)
        if session is None:
            raise errors.not_found("There is no such lab session.")
        activity = QuestActivity.objects.select_related("event").get(pk=session.activity_id)
        event = activity.event
        scope.require_operator(
            me, session, event=event, now=now, window_minutes=settings.result_upload_window_minutes
        )
        return Desk(me, event, activity, session, now, settings.result_upload_window_minutes)
    # An EventContext (4.8e staff verification): the SideQuest event itself, no lab session.
    from apps.events import locks as event_locks
    from apps.events.scope import grant_context

    event_locks.lock_rows(RegisterableEvent, [context.event_id], locks.KEY_SHARE)
    event = RegisterableEvent.objects.filter(pk=context.event_id).first()
    activity = QuestActivity.objects.filter(event_id=context.event_id, active=True).first()
    if event is None or activity is None:
        raise errors.not_found("There is no such SideQuest event.")
    if me.role not in scope.DIRECT_ROLES and not access_selectors.has_permission(
        me, "PROCTOR", context=grant_context(event), now=now
    ):
        raise errors.forbidden(scope.NOT_OPERATOR)
    return Desk(me, event, activity, None, now, settings.result_upload_window_minutes)
