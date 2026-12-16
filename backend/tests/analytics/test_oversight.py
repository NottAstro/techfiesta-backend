# ruff: noqa: E501
"""4.14a2: Proctor and reviewer oversight (FR-ANL-9, 10; FR-AUD-6; AT-AUD-05) and the FR-SEC-2 indicators
for terminals, lookup keys and outlying Proctors, through the real SideQuest routes."""

from __future__ import annotations

import json
import uuid
from datetime import datetime

import pytest
from django.conf import settings

from apps.analytics.reports import common, oversight
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.sidequest import clock, review
from apps.sidequest.models import Attempt, ReviewDecision
from tests.analytics.world import admin_api, fetch, group, value
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import allow_attempts, attempt_for, row_for, upload
from tests.sidequest.mystery.test_mystery_config_and_api import (
    MYSTERY_VERIFY,
    _create_submit_approve_activate,
    _make_level,
)
from tests.sidequest.world import LAB, World, call, ist, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture(autouse=True)
def at(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


def test_the_outlier_rule_is_median_two_mads_or_fifteen_points_with_a_minimum_volume():
    def person(flagged, handled=20, approved=0, decided=0, pk=0):
        return {
            "actor": {"id": pk},
            "handled": handled,
            "proctored": handled,
            "lab_flagged": flagged,
            "flagged": flagged,
            "approved": approved,
            "decided": decided,
        }

    # MAD is 0 (most flag 5%): only a gap over 15 points counts; 4 of 20 is exactly 15 and stays inside
    found = [
        person(1, pk=1),
        person(1, pk=2),
        person(1, pk=3),
        person(4, pk=4),
        person(5, pk=5),
        person(19, handled=19, pk=6),
    ]
    medians = oversight.judge(found, 20)
    assert [r["outlier"] for r in found] == [
        [],
        [],
        [],
        [],
        ["flag_rate"],
        [],
    ]  # 19 handled: below the volume
    assert medians == {"flag_rate": 5.0, "approval_rate": None}
    assert found[5]["flag_rate"] == 100.0 and found[0]["approval_rate"] is None
    # MAD above 0: median 10%, MAD 5 points, so more than 10 points out
    found = [person(1), person(2), person(3), person(2), person(1), person(10)]
    oversight.judge(found, 20)
    assert [bool(r["outlier"]) for r in found] == [False, False, False, False, False, True]
    # two peers can never exceed two MADs
    pair = [person(0), person(20)]
    oversight.judge(pair, 20)
    assert [r["outlier"] for r in pair] == [[], []]
    # approval everything
    found = [person(0, approved=a, decided=20) for a in (10, 10, 10, 20)]
    oversight.judge(found, 20)
    assert [r["outlier"] for r in found] == [[], [], [], ["approval_rate"]]
    # a reviewer who neither starts nor flags is not a flag-rate peer: pooled, their 0% would make the median
    # 0 and every ordinary Proctor (20%) an outlier
    proctors = [person(4), person(4), person(4), person(4)]
    reviewers = [{**person(0, handled=40), "proctored": 0} for _ in range(5)]
    assert oversight.judge(proctors + reviewers, 20)["flag_rate"] == 20.0
    assert not any(r["outlier"] for r in proctors + reviewers)


@pytest.fixture
def lab():
    world = World()
    allow_attempts(10)
    world.proctor(world.volunteer, session=True)
    who = [world.registered() for _ in range(3)]
    attempts = []
    for i, participant in enumerate(who):
        attempts.append(attempt_for(world, participant, finish=True, operator=world.admin))
        # the third result names a terminal other than the assigned one
        row = row_for(world, attempts[i], participant, **({"terminal": world.t2.code} if i == 2 else {}))
        response = upload(signed_in(world.sqm), world.session.ref, xb.result_file([row]))
        assert response.status_code == 201, response.content
    attempts = [Attempt.objects.get(pk=a.pk) for a in attempts]
    approve = call(
        signed_in(world.sqm),
        "POST",
        f"{LAB}/attempts/{attempts[0].ref}/review",
        {"decision": "APPROVE", "version": attempts[0].version},
    )
    assert approve.status_code == 200, approve.content
    flagged = signed_in(world.volunteer).client
    response = flagged.post(
        f"{LAB}/attempts/{attempts[1].ref}/flag",
        {"observation": "PHONE", "reason": "Phone visible"},
        HTTP_X_CSRFTOKEN=flagged.cookies[settings.CSRF_COOKIE_NAME].value,
    )
    assert response.status_code in (200, 201), response.content
    return world, who, attempts


def spans() -> list[dict]:
    """The pinned SideQuest clock stamps some actions in February 2027; the database stamps others now."""
    today = datetime.now(common.IST).date().isoformat()
    return [{"from": today, "to": today}, {"from": "2027-02-01", "to": "2027-02-03"}]


@pytest.mark.srs("FR-ANL-9", "FR-AUD-6", "AT-AUD-05", "FR-ANL-10", "FR-ANL-2")
def test_the_oversight_report_and_the_sidequest_group_count_the_real_actions(lab):
    world, who, _attempts = lab
    api = admin_api()
    rows = {}
    for span in spans():
        for row in fetch(api, "oversight", **span)["results"]:
            mine = rows.setdefault(
                row["actor"]["id"], {"started": 0, "approved": 0, "flagged": 0, "decided": 0}
            )
            for k in mine:
                mine[k] = max(mine[k], row[k])
    assert rows[world.admin.pk]["started"] == 3
    assert (rows[world.sqm.pk]["approved"], rows[world.sqm.pk]["decided"]) == (1, 1)  # a review approval
    assert rows[world.volunteer.pk]["flagged"] == 1
    assert not {p.pk for p in who} & set(rows)

    body = group(api, "sidequest")
    assert value(body, "sidequest.attempts") == 3
    assert value(body, "sidequest.active.day1") == 3
    assert value(body, "sidequest.tier.EASY") == 3
    assert value(body, "sidequest.flag_rate") == 33.3 and value(body, "sidequest.approved_share") == 33.3
    assert value(body, "sidequest.unresolved_flags") == 1
    text = json.dumps([body, fetch(api, "oversight")])
    for participant in who:
        assert participant.unique_user_id not in text and participant.sap_id not in text


@pytest.mark.srs("FR-SEC-2", "FR-SEC-3")
def test_terminal_and_lookup_key_indicators_name_the_participant_and_write_nothing(lab):
    world, who, _attempts = lab
    api = admin_api()

    def rows(kind, **params):
        for span in spans():
            found = fetch(api, "indicators", kind=kind, **span, **params)["results"][0]["rows"]
            if found:
                return found
        return []

    mismatch = rows("terminal_mismatch")
    assert [(r["unique_user_id"], r["count"]) for r in mismatch] == [(who[2].unique_user_id, 1)]
    assert rows("terminal_mismatch", threshold=2) == []
    assert rows("lookup_keys") == []  # one key only so far
    looked = call(
        signed_in(world.volunteer),
        "POST",
        f"{LAB}/lookup",
        {"session": world.session.ref, "sap_id": who[0].sap_id},
    )
    assert looked.status_code == 200, looked.content
    before = AuditLog.objects.count()
    keys = rows("lookup_keys")
    assert [(r["unique_user_id"], r["count"]) for r in keys] == [(who[0].unique_user_id, 2)]
    assert AuditLog.objects.count() == before  # surfaced only: nothing flagged, blocked or written
    url = "/api/admin/analytics/indicators"
    assert api.client.get(url, {"kind": "terminal_mismatch", "threshold": "1"}).status_code == 200
    assert api.client.get(url, {"kind": "lookup_keys", "threshold": "1"}).status_code == 400
    assert api.client.get(url, {"kind": "proctor_outliers", "threshold": "1"}).status_code == 400


@pytest.mark.srs("FR-ANL-10", "AT-AUD-05", "FR-SEC-2")
def test_an_outlying_proctor_is_surfaced_in_the_indicator_and_the_health_figure(lab, monkeypatch):
    def fake(window):
        def row(pk, flagged):
            return {
                "actor": {"id": pk, "name": f"Staff {pk}", "role": "VOLUNTEER"},
                "handled": 30,
                "started": 30,
                "proctored": 30,
                "lab_flagged": flagged,
                "decided": 0,
                "approved": 0,
                "flagged": flagged,
            }

        return [row(1, 1), row(2, 1), row(3, 1), row(4, 29)]

    monkeypatch.setattr(oversight, "rows", fake)
    api = admin_api()
    result = fetch(api, "indicators", kind="proctor_outliers")["results"][0]
    assert result["threshold"] == 20
    assert [(r["actor"]["id"], r["deviates"], r["unique_user_id"]) for r in result["rows"]] == [
        (4, ["flag_rate"], None)
    ]
    report = fetch(api, "oversight")
    assert report["results"][0]["actor"]["id"] == 4 and report["results"][0]["outlier"] == ["flag_rate"]
    assert value(group(api, "health"), "health.indicator.proctor_outliers") == 1


@pytest.mark.srs("FR-ANL-9", "FR-AUD-6")
def test_a_staff_mystery_verification_is_started_and_verified_never_a_review_approval():
    world = World()
    level = _make_level(world, reward_coins=25)
    _create_submit_approve_activate(world, level_id=level["id"], activity_kind="MANUAL", coin_reward=25)
    participant = world.registered()
    response = call(
        signed_in(world.admin),
        "POST",
        MYSTERY_VERIFY,
        {
            "identifier_type": "unique_user_id",
            "identifier": participant.unique_user_id,
            "reason": "Seen",
            "approve": True,
        },
    )
    assert response.status_code == 201 and response.json()["attempt"]["state"] == "REWARDED", response.content
    api = admin_api()
    rows = {}
    for span in spans():
        for row in fetch(api, "oversight", **span)["results"]:
            if row["actor"]["id"] == world.admin.pk:
                for key in ("started", "handled", "decided", "approved", "verified", "flagged", "proctored"):
                    rows[key] = max(rows.get(key, 0), row[key])
                rows.setdefault("rates", set()).add((row["flag_rate"], row["approval_rate"]))
    rates = rows.pop("rates")
    assert rows == {
        "started": 1,
        "handled": 1,
        "decided": 0,
        "approved": 0,
        "verified": 1,
        "flagged": 0,
        "proctored": 0,
    }
    assert {approval for _flag, approval in rates} == {None}
    assert {flag for flag, _approval in rates} == {None}  # a booth verifier is no flag-rate peer


@pytest.mark.srs("FR-ANL-9", "FR-AUD-6")
def test_a_reviewed_staff_mystery_submission_is_a_decision_even_by_its_own_operator():
    world = World()
    level = _make_level(world, reward_coins=25)
    _create_submit_approve_activate(world, level_id=level["id"], activity_kind="MANUAL", coin_reward=25)
    participant = world.registered()
    admin = signed_in(world.admin)
    body = {"identifier_type": "unique_user_id", "identifier": participant.unique_user_id, "reason": "Seen"}
    response = call(admin, "POST", MYSTERY_VERIFY, body | {"approve": False})
    assert response.status_code == 201, response.content
    attempt = Attempt.objects.get(ref=response.json()["attempt"]["ref"])
    review.review_attempt(
        actor_id=world.admin.pk, attempt_ref=attempt.ref, decision="APPROVE", correlation_id=uuid.uuid4()
    )
    api = admin_api()
    found = [
        r
        for s in spans()
        for r in fetch(api, "oversight", **s)["results"]
        if r["actor"]["id"] == world.admin.pk
    ]
    assert max(r["decided"] for r in found) == 1 and max(r["approved"] for r in found) == 1
    assert all(r["verified"] == 0 and r["proctored"] == 0 for r in found)


@pytest.mark.srs("FR-AUD-6")
@pytest.mark.parametrize(
    "code", ["MYSTERY_VERIFIED", "mystery_verified", "FORCE_SETTLE", "FORCE_SETTLE_DENY"]
)
def test_a_lab_review_cannot_claim_a_reserved_reason_code(lab, code):
    world, _who, attempts = lab
    attempt = Attempt.objects.get(pk=attempts[2].pk)
    before = attempt.state
    assert before in review.REVIEWABLE_STATES
    with pytest.raises(ApiError) as refused:
        review.review_attempt(
            actor_id=world.admin.pk,
            attempt_ref=attempt.ref,
            decision="APPROVE",
            reason_code=code,
            correlation_id=uuid.uuid4(),
        )
    assert refused.value.status == 400
    attempt.refresh_from_db()
    before = attempt.state
    assert before in review.REVIEWABLE_STATES
    assert not ReviewDecision.objects.filter(attempt=attempt).exists()
