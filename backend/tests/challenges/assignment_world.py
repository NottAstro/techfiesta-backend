# ruff: noqa: S101
"""TEST-ONLY world for the 4.9b tests: the SideQuest world (a real attempt, import and review, so the real
4.8c hook creates the trigger) plus challenge pools built through the real services. Fees, rewards and
offsets are fixtures, never festival values."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from apps.accounts.models import Account
from apps.challenges import assignment, participation, service
from apps.challenges.models import ChallengeAssignment, ChallengePool, ChallengeTrigger, PoolState
from apps.events.models import RegisterableEvent
from apps.festival.models import PlatformSettings
from apps.ledger.models import LedgerEntry
from apps.sidequest import clock
from apps.sidequest.models import Attempt, ExternalHandle, QuestActivity
from tests.registrations.helpers import make_event
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import allow_attempts, attempt_for, row_for, upload
from tests.sidequest.world import LAB, World, call, ist, signed_in

CURRENT = "/api/challenges/current"


def cid() -> uuid.UUID:
    return uuid.uuid4()


def definition(**over) -> dict:
    data = {
        "name": "Visit the stall",
        "description": "Go to the stall.",
        "failure_conditions": "Not done by the deadline.",
        "acceptance_offset_minutes": 30,
        "completion_offset_minutes": 120,
        "verification_method": "STAFF_VERIFIED",
        "reward_coins": 8,
        "is_free": True,
    }
    data.update(over)
    return data


LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)


def go_live(at: datetime | None = LONG_AGO) -> None:
    """ED-C32: the go-live marker, written directly (the service refuses a past value)."""
    PlatformSettings.objects.filter(pk=1).update(challenges_live_since=at)


class ChallengeWorld(World):
    def __init__(self, tag: str = "") -> None:
        super().__init__(tag)
        allow_attempts(10)
        go_live()

    def event_row(self, *, paid: bool = False) -> RegisterableEvent:
        """A published SOLO event that takes registrations for the whole festival."""
        event = make_event(fee=10_000 if paid else 0, closes_in=timedelta(days=400))
        return RegisterableEvent.objects.get(pk=event.pk)

    def pool(self, *definitions: dict, day: int = 1, state: str = "ACTIVE"):
        pool = service.create_pool(
            actor=self.sqm, data={"name": "Pool", "festival_day": day}, correlation_id=cid()
        )
        for data in definitions or (definition(),):
            pool, _ = service.add_definition(
                actor=self.sqm, pool_ref=pool.ref, data=data, version=pool.version, correlation_id=cid()
            )
        steps = [("submit", self.sqm), ("approve", self.admin), ("activate", self.sqm)]
        keep = {"DRAFT": 0, "PENDING_APPROVAL": 1, "APPROVED": 2, "ACTIVE": 3}[state]
        for name, actor in steps[:keep]:
            pool = getattr(service, name)(
                actor=actor, pool_ref=pool.ref, version=pool.version, correlation_id=cid()
            )
        return pool

    def submitted(self, who=None) -> tuple:
        """An imported attempt that waits for review."""
        who = who or self.registered()
        bound = ExternalHandle.objects.filter(participant=who).values_list("handle", flat=True).first()
        attempt = attempt_for(self, who, handle=bound, finish=True, terminal=self.t1.code)
        done = upload(
            signed_in(self.sqm),
            self.session.ref,
            xb.result_file([row_for(self, attempt, who, accuracy=98)]),
        )
        assert done.status_code == 201, done.content
        return who, Attempt.objects.get(pk=attempt.pk)

    def review(self, attempt) -> None:
        done = call(
            signed_in(self.sqm),
            "POST",
            f"{LAB}/attempts/{attempt.ref}/review",
            {"decision": "APPROVE", "notes": "Clean", "version": attempt.version},
        )
        assert done.status_code == 200, done.content

    def approved(self, who=None) -> tuple:
        who, attempt = self.submitted(who)
        self.review(attempt)
        return who, Attempt.objects.get(pk=attempt.pk)

    def assigned(self, who=None) -> tuple:
        """A human approval, then the worker. Needs an active pool."""
        who, _ = self.approved(who)
        assignment.process_due()
        return who, ChallengeAssignment.objects.get(participant=who)

    def act(self, who, row, action: str, *, status: int = 200) -> dict:
        done = call(signed_in(who), "POST", f"/api/challenges/{row.ref}/{action}", {})
        assert done.status_code == status, (done.status_code, done.content)
        return done.json()

    def current(self, who) -> list[dict]:
        done = call(signed_in(who), "GET", CURRENT)
        assert done.status_code == 200, done.content
        return done.json()["challenges"]


def reload(row):
    return type(row).objects.get(pk=row.pk)


def trigger_of(who) -> ChallengeTrigger:
    return ChallengeTrigger.objects.get(participant=who)


def entries_of(row) -> list[tuple[str, int]]:
    found = LedgerEntry.objects.filter(source_type="challenge_assignment", source_id=str(row.pk))
    return [(e.type, e.amount) for e in found.order_by("pk")]


def emailed_assignment(*, name: str, accept: bool) -> tuple[Account, ChallengeAssignment]:
    """For the email template tests: a participant called `name` with a real assignment (accepted when
    `accept`). The SideQuest clock is pinned to Day 1 only while it is built."""
    real = clock.instant
    clock.instant = lambda: ist(1, 10, 0)
    try:
        QuestActivity.objects.update(active=False)  # a test may build several worlds
        ChallengePool.objects.filter(state=PoolState.ACTIVE).update(state=PoolState.RETIRED)
        world = ChallengeWorld(tag=uuid.uuid4().hex[:6])
        world.pool()
        who, row = world.assigned()
        if accept:
            row = participation.accept(account=who, ref=row.ref, correlation_id=cid())
    finally:
        clock.instant = real
    Account.objects.filter(pk=who.pk).update(full_name=name)
    who.refresh_from_db()
    return who, row
