# ruff: noqa: S101, S106
"""TEST-ONLY world builder for the 4.8a SideQuest tests. Test modules import it absolutely
(`from tests.sidequest.world import ...`): `tests/` has no `__init__.py` files.

The clock is the sidequest clock hook (`apps.sidequest.clock.instant`), pinned by the `at` fixture to an IST
instant; the festival runs 2027-02-01 to 2027-02-03 (days 1 to 3). Registrations are seeded with the
4.6a1 `set_confirmed` stand-in until 4.6b1a builds the real confirm path; nothing here invents a festival
value
beyond what a test needs (tier rewards are fixtures)."""

from __future__ import annotations

import itertools
import json
import uuid
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from django.conf import settings

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.events import service as event_service
from apps.festival.models import FestivalDay, PlatformSettings
from apps.sidequest import configuration
from apps.sidequest.models import (
    DifficultyTier,
    LabDayWindow,
    LabSession,
    QuestActivity,
    Terminal,
)
from tests.access.helpers import make_grant, signed_in
from tests.accounts.auth_api import Api, account
from tests.registrations.helpers import set_confirmed

IST = ZoneInfo("Asia/Kolkata")
START = date(2027, 2, 1)
_n = itertools.count(1)
LAB = "/api/staff/sidequest"
ADMIN = "/api/admin/sidequest"


def ist(day: int = 1, hour: int = 10, minute: int = 0) -> datetime:
    return datetime(2027, 2, day, hour, minute, tzinfo=IST)


def seed_festival() -> None:
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=START, festival_end_date=date(2027, 2, 3)
    )
    for number in (1, 2, 3):
        FestivalDay.objects.get_or_create(day_number=number)


def person(role: str, *, sap: bool = False, **kw) -> Account:
    n = next(_n)
    return account(role=role, sap=f"7{n:07d}0"[:10] if sap else None, **kw)


def participant(*, sap: bool = True, **kw) -> Account:
    return person(Role.PARTICIPANT, sap=sap, **kw)


class World:
    """An Admin, a SideQuest event with its Typing activity, three tiers, two terminals and a Day 1 window."""

    def __init__(self, tag: str = "") -> None:
        """`tag` makes the terminal codes unique when a committed database builds several worlds."""
        seed_festival()
        self.admin = person(Role.ADMIN)
        self.sqm = person(Role.SIDEQUEST_MANAGER)
        self.volunteer = person(Role.VOLUNTEER)
        self.coordinator = person(Role.EVENT_COORDINATOR)
        self.event = event_service.create_event(
            {
                "title": f"Typing Quest {next(_n)}",
                "slug": f"typing-quest-{next(_n)}",
                "requires_sidequest_linkage": True,
            },
            actor=self.admin,
            correlation_id=uuid.uuid4(),
        )
        self.activity, _ = configuration.create_activity(
            actor=self.admin,
            quest_type="TYPING",
            event_id=self.event.pk,
            title="Typing Quest",
            correlation_id=uuid.uuid4(),
        )
        self.tiers = {}
        for code, label in (("EASY", "Easy"), ("MEDIUM", "Medium"), ("PROGRAMMER", "Programmer")):
            self.tiers[code] = configuration.create_tier(
                actor=self.admin,
                activity_id=self.activity.pk,
                fields={"code": code, "label": label, "reward_coins": 10},  # a fixture, not a festival value
                correlation_id=uuid.uuid4(),
            )
        self.t1 = configuration.create_terminal(
            actor=self.admin, code=f"LAB-A-01{tag}", label="", correlation_id=uuid.uuid4()
        )
        self.t2 = configuration.create_terminal(
            actor=self.admin, code=f"LAB-A-02{tag}", label="", correlation_id=uuid.uuid4()
        )
        if not LabDayWindow.objects.filter(day_id=1).exists():  # a committed database builds several worlds
            configuration.set_window(
                actor=self.admin,
                day_number=1,
                opens=time(9),
                closes=time(17),
                version=None,
                correlation_id=uuid.uuid4(),
            )
        self.session, _ = configuration.open_session(
            actor=self.sqm,
            activity_id=self.activity.pk,
            day_number=1,
            label="Day 1, Lab A",
            correlation_id=uuid.uuid4(),
        )

    def proctor(self, who: Account | None = None, *, session: bool = False, **fields):
        holder = who or self.volunteer
        if session:
            fields["scope_lab_session"] = self.session
        return make_grant(holder, self.admin, "PROCTOR", **fields)

    def registered(self, *, sap: bool = True, **kw) -> Account:
        p = participant(sap=sap, **kw)
        set_confirmed(p, self.event)
        return p

    def reload_session(self) -> LabSession:
        return LabSession.objects.get(pk=self.session.pk)

    def reload(self, obj):
        return type(obj).objects.get(pk=obj.pk)


def call(api: Api, method: str, url: str, body: dict | None = None, **headers):
    token = api.client.cookies[settings.CSRF_COOKIE_NAME].value
    extra = {
        "HTTP_X_CSRFTOKEN": token,
        **{f"HTTP_{k.upper().replace('-', '_')}": v for k, v in headers.items()},
    }
    if method == "GET":
        return api.client.get(url, **extra)
    return api.client.generic(method, url, json.dumps(body or {}), "application/json", **extra)


_keys = itertools.count(1)


def key() -> str:
    return f"key-{next(_keys):08d}-{uuid.uuid4().hex[:8]}"


def start_body(checkin_ref: str, terminal: str = "LAB-A-01", tier: str = "EASY", **extra) -> dict:
    return {"checkin": checkin_ref, "terminal": terminal, "tier": tier, **extra}


def do_checkin(api: Api, world: World, who: Account, *, session: LabSession | None = None):
    return call(
        api,
        "POST",
        f"{LAB}/checkin",
        {"session": (session or world.session).ref, "unique_user_id": who.unique_user_id},
    )


def do_start(api: Api, checkin_ref: str, *, idem: str | None = None, **kw):
    return call(
        api, "POST", f"{LAB}/attempts", start_body(checkin_ref, **kw), **{"Idempotency-Key": idem or key()}
    )


__all__ = [
    "AccountState",
    "SecurityState",
    "DifficultyTier",
    "LabDayWindow",
    "QuestActivity",
    "Terminal",
    "signed_in",
    "ADMIN",
    "LAB",
]
