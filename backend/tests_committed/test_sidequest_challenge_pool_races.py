# ruff: noqa: S101
"""4.9a challenge pools under concurrency (plan race C-9 and the one-active-pool rule): real worker
connections that commit. The `sidequest` prefix keeps the committed pools after the suites that change the
festival days. Worker `first` pauses while it holds the pool row, `second` must be seen blocked by it."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts.models import Role
from apps.challenges import service
from apps.challenges.models import ChallengePool, ChallengePoolVersion, PoolState
from tests.sidequest.world import person, seed_festival
from tests_committed.race import committed, pause_race

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-CHL-7a", "FR-CHL-7b", scope="infrastructure")]


def cid() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def staff():
    def build():
        seed_festival()
        ChallengePool.objects.filter(state=PoolState.ACTIVE).update(state=PoolState.RETIRED)
        return person(Role.ADMIN), person(Role.SIDEQUEST_MANAGER)

    return committed(build)


def waiting_pool(staff, *, state: str = PoolState.PENDING_APPROVAL) -> ChallengePool:
    admin, sqm = staff

    def build():
        pool = service.create_pool(actor=sqm, data={"name": "Race", "festival_day": 3}, correlation_id=cid())
        pool, _ = service.add_definition(
            actor=sqm,
            pool_ref=pool.ref,
            data={
                "name": "One",
                "description": "Do it.",
                "failure_conditions": "Not done.",
                "acceptance_offset_minutes": 30,
                "completion_offset_minutes": 60,
                "verification_method": "STAFF_VERIFIED",
                "reward_coins": 5,
                "is_free": True,
            },
            version=pool.version,
            correlation_id=cid(),
        )
        pool = service.submit(actor=sqm, pool_ref=pool.ref, version=pool.version, correlation_id=cid())
        if state == PoolState.APPROVED:
            pool = service.approve(actor=admin, pool_ref=pool.ref, version=pool.version, correlation_id=cid())
        return pool

    return committed(build)


def change(actor, pool: ChallengePool):
    ref = committed(lambda: pool.definitions.get().ref)
    return lambda: (
        service.update_definition(
            actor=actor,
            pool_ref=pool.ref,
            definition_ref=ref,
            changes={"reward_coins": 500},
            version=pool.version,
            correlation_id=cid(),
        )[0].state
    )


def approval(actor, pool: ChallengePool):
    return lambda: (
        service.approve(actor=actor, pool_ref=pool.ref, version=pool.version, correlation_id=cid()).state
    )


def stored(pool: ChallengePool):
    def read():
        row = ChallengePool.objects.get(pk=pool.pk)
        approved = [
            s["definitions"][0]["reward_coins"]
            for s in ChallengePoolVersion.objects.filter(pool=row).values_list("snapshot", flat=True)
        ]
        return row.state, row.definitions.get().reward_coins, approved

    return committed(read)


def test_c9_an_edit_waits_for_the_approval_and_then_takes_it_back(staff, monkeypatch, observer):
    admin, sqm = staff
    pool = waiting_pool(staff)
    results = pause_race(
        monkeypatch,
        observer,
        approval(admin, pool),
        change(sqm, pool),
        owner=service,
        name="_require_approvable",
    )
    assert results["first"] == ("ok", PoolState.APPROVED)
    assert results["second"] == ("ok", PoolState.PENDING_APPROVAL)
    assert stored(pool) == (PoolState.PENDING_APPROVAL, 500, [5])  # Admin approved 5, never 500


def test_c9_an_approval_that_waits_for_an_edit_is_refused_as_stale(staff, monkeypatch, observer):
    admin, sqm = staff
    pool = waiting_pool(staff)
    results = pause_race(
        monkeypatch, observer, change(sqm, pool), approval(admin, pool), owner=service, name="_apply"
    )
    assert results["first"] == ("ok", PoolState.PENDING_APPROVAL)
    assert results["second"][:2] == ("refused", 409)
    assert stored(pool) == (PoolState.PENDING_APPROVAL, 500, [])


def test_two_activations_for_one_day_leave_one_active_pool(staff, monkeypatch, observer):
    admin, sqm = staff
    one, two = (waiting_pool(staff, state=PoolState.APPROVED) for _ in range(2))

    def activation(actor, pool):
        return lambda: (
            service.activate(actor=actor, pool_ref=pool.ref, version=pool.version, correlation_id=cid()).state
        )

    results = pause_race(
        monkeypatch, observer, activation(admin, one), activation(sqm, two), owner=service, name="_record"
    )
    assert results["first"] == ("ok", PoolState.ACTIVE)
    assert results["second"][:2] == ("refused", 409)
    active = committed(lambda: ChallengePool.objects.filter(state=PoolState.ACTIVE).count())
    assert active == 1
