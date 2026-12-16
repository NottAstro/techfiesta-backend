# ruff: noqa: E501
"""4.9c: the staff monitor, decision and evidence routes, role by role and grant by grant (CL-20, CL-24)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.access.models import PermissionGrant
from apps.accounts.models import Role
from apps.challenges.models import AssignmentState as S
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, definition, reload
from tests.content import test_content_images_fixtures as images
from tests.festival.fest_helpers import make_account
from tests.sidequest.world import call, ist, signed_in

pytestmark = pytest.mark.django_db

BASE = "/api/staff/challenges/assignments"


@pytest.fixture(autouse=True)
def at(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


@pytest.fixture
def world(db):
    return ChallengeWorld()


def under_review(world):
    from tests.challenges.test_evidence_routes import upload

    world.pool(definition(verification_method="EVIDENCE_REVIEWED", requires_evidence=True))
    who, row = world.assigned()
    world.act(who, row, "accept")
    assert upload(who, row, [images.png_plain()]).status_code == 201
    return who, reload(row)


def grant(world, who, *, event=None):
    PermissionGrant.objects.create(
        account=who,
        permission="SIDEQUEST_REVIEW",
        scope_event=event,
        granted_by=world.admin,
        reason="Test grant",
    )


def get(who, path=""):
    return call(signed_in(who), "GET", BASE + path)


def decide(who, row, body):
    return call(signed_in(who), "POST", f"{BASE}/{row.ref}/verify", body)


def test_the_monitor_and_the_queue_by_role(world):
    participant, row = under_review(world)
    listed = get(world.sqm, "?state=UNDER_REVIEW")
    assert listed.status_code == 200, listed.content
    assert [r["ref"] for r in listed.json()["results"]] == [row.ref]
    assert listed.json()["counts"]["states"] == {"UNDER_REVIEW": 1}
    detail = get(world.sqm, f"/{row.ref}").json()["assignment"]
    assert detail["can_review"] and len(detail["evidence"]) == 1
    assert "full_name" not in str(detail) and participant.email not in str(detail)

    coins = make_account(Role.COIN_MANAGER)
    seen = get(coins, f"/{row.ref}").json()["assignment"]
    assert seen["evidence"] == [] and not seen["can_review"]
    body = {"decision": "COMPLETE", "reason": "ok"}
    assert decide(coins, row, body).status_code == 403
    file_path = f"/{row.ref}/evidence/{detail['evidence'][0]['file_ref']}"
    assert get(coins, file_path).status_code == 403
    for role in (Role.VOLUNTEER, Role.VENDOR, Role.PARTICIPANT):
        who = make_account(role)
        assert get(who).status_code == 403 and decide(who, row, body).status_code == 403
        assert get(who, file_path).status_code == 403
    served = get(world.sqm, file_path)
    assert served.status_code == 200 and served["Content-Type"] == "application/octet-stream"
    assert served["Content-Disposition"].startswith("attachment")
    assert served["X-Content-Type-Options"] == "nosniff" and "sandbox" in served["Content-Security-Policy"]


def test_a_coordinator_sees_and_decides_only_within_a_grant(world):
    _, row = under_review(world)
    other = world.event_row()
    scoped_elsewhere = make_account(Role.EVENT_COORDINATOR)
    grant(world, scoped_elsewhere, event=other)
    nobody = make_account(Role.EVENT_COORDINATOR)
    for who in (scoped_elsewhere, nobody):
        assert get(who).json()["count"] == 0
        assert get(who, f"/{row.ref}").status_code == 404
        assert decide(who, row, {"decision": "COMPLETE", "reason": "ok"}).status_code == 403
    # the challenge has no required event, so only an unscoped grant counts
    holder = make_account(Role.EVENT_COORDINATOR)
    grant(world, holder)
    assert get(holder).json()["count"] == 1 and "skipped" not in get(holder).json()["counts"]
    done = decide(holder, row, {"decision": "COMPLETE", "reason": "ok"})
    assert done.status_code == 200, done.content
    assert done.json()["assignment"]["state"] == S.REWARDED
    assert done.json()["assignment"]["verified_by"] == "EVENT_COORDINATOR"


def test_an_event_grant_counts_for_that_events_challenge(world):
    event = world.event_row()
    world.pool(definition(requires_registration=True, required_event_id=event.pk))
    _, row = world.assigned()
    holder = make_account(Role.EVENT_COORDINATOR)
    grant(world, holder, event=event)
    assert [r["ref"] for r in get(holder).json()["results"]] == [row.ref]


def test_filters_and_refusals(world, monkeypatch):
    who, row = under_review(world)
    assert get(world.admin, f"?participant={who.unique_user_id}&day=1").json()["count"] == 1
    for query in ("?participant=NOBODY", "?day=2", "?blocked=true", "?deferred=true", "?state=REWARDED"):
        assert get(world.admin, query).json()["count"] == 0, query
    for query in ("?state=NO", "?day=x", "?blocked=1", "?colour=red"):
        assert get(world.admin, query).status_code == 400, query
    assert get(world.admin, "/CA-00000000").status_code == 404
    for body in ({"decision": "COMPLETE"}, {"decision": "X", "reason": "r"}, {"reason": "r", "extra": 1}):
        assert decide(world.admin, row, body).status_code == 400, body
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0) + timedelta(hours=1))
    assert decide(world.admin, row, {"decision": "FAIL", "reason": "Wrong stall"}).status_code == 200
    assert reload(row).state == S.FAILED
