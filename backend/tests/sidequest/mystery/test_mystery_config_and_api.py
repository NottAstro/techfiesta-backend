# ruff: noqa: S101, S106, E501
"""Mystery Quest backend API, RBAC, secrecy/no-oracle, verification paths, upload safety, and ledger
reward tests (slice 4.8e; SRS §7.10 FR-SQ-54..58, FR-SQ-43, FR-SQ-52, FR-DATA-11a..11c; AT-SQ-33..35e,
AT-SQ-51..53). Synthetic fixtures only.
"""

from __future__ import annotations

import io
import logging
import pathlib
import re
import uuid
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.utils import timezone

from apps.accounts import throttles
from apps.accounts.models import AccountState, Role
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.festival.models import PlatformSettings
from apps.files import service as files
from apps.files.models import StoredFile
from apps.ledger import corrections
from apps.ledger.models import Balance
from apps.registrations.models import Registration
from apps.sidequest import configuration, leaderboard, verify
from apps.sidequest.models import (
    Attempt,
    AttemptState,
    MysteryQuestConfig,
    MysteryQuestConfigVersion,
    SideQuestSettings,
)
from tests.access.helpers import signed_in
from tests.accounts.auth_api import Api
from tests.attendance.helpers import live_event
from tests.content import test_content_images_fixtures as imgfx
from tests.registrations.helpers import set_confirmed
from tests.sidequest.world import ADMIN, LAB, call, ist, person
from tests.sidequest.xlsx_build import build as make_xlsx

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("at")]  # Day 1, 10:00 IST

MYSTERY_ADMIN = f"{ADMIN}/mystery"
MYSTERY_LEVELS = f"{MYSTERY_ADMIN}/levels"
MYSTERY_VERIFY = f"{LAB}/mystery/verify"
MYSTERY_TODAY = "/api/sidequest/mystery/today"
MYSTERY_ANSWER = "/api/sidequest/mystery/answer"
MYSTERY_PHOTO = "/api/sidequest/mystery/photo"


def _make_level(world, *, code="MYSTERY_L1", label="Level 1", reward_coins=60, daily_limit=3):
    api = signed_in(world.admin)
    res = call(
        api,
        "POST",
        MYSTERY_LEVELS,
        {
            "event_id": world.event.pk,
            "code": code,
            "label": label,
            "reward_coins": reward_coins,
            "daily_limit": daily_limit,
        },
    )
    assert res.status_code == 201, res.content
    return res.json()["level"]


def _create_submit_approve_activate(
    world,
    *,
    author=None,
    level_id: int,
    day: int = 1,
    activity_kind: str = "CLUE",
    expected_answer: str | None = "Blueberry Hill",
    target_event_id: int | None = None,
    opens_local: str = "09:00",
    closes_local: str = "18:00",
    coin_reward: int = 60,
    attempt_limit: int | None = 2,
    activate: bool = True,
    evidence_constraints: dict | None = None,
    eligibility_rules: dict | None = None,
):
    auth = signed_in(author or world.sqm)
    body = {
        "festival_day": day,
        "title": f"Mystery {activity_kind} Day {day}",
        "description": "Solve today's challenge carefully.",
        "level_id": level_id,
        "opens_local": opens_local,
        "closes_local": closes_local,
        "activity_kind": activity_kind,
        "coin_reward": coin_reward,
        "attempt_limit": attempt_limit,
    }
    if expected_answer is not None and activity_kind == "CLUE":
        body["expected_answer"] = expected_answer
    if target_event_id is not None and activity_kind == "SESSION_ATTENDANCE":
        body["target_event_id"] = target_event_id
    if evidence_constraints is not None:
        body["evidence_constraints"] = evidence_constraints
    if eligibility_rules is not None:
        body["eligibility_rules"] = eligibility_rules
    c = call(auth, "POST", MYSTERY_ADMIN, body)
    assert c.status_code == 201, c.content
    cfg = c.json()["config"]
    sub = call(auth, "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/submit", {"version": cfg["version"]})
    assert sub.status_code == 200, sub.content
    adm = signed_in(world.admin)
    app = call(adm, "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/approve", {"version": cfg["version"]})
    assert app.status_code == 200, app.content
    if not activate:
        return app.json()["config"]
    act = call(
        signed_in(world.sqm), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/activate", {"version": cfg["version"]}
    )
    assert act.status_code == 200, act.content
    return act.json()["config"]


def _post_photo(
    api: Api,
    content: bytes,
    *,
    filename: str = "proof.png",
    content_type: str = "image/png",
    field: str = "photo",
):
    from django.conf import settings as dj_settings

    token = api.client.cookies[dj_settings.CSRF_COOKIE_NAME].value
    f = SimpleUploadedFile(filename, content, content_type=content_type)
    return api.client.post(MYSTERY_PHOTO, {field: f}, HTTP_X_CSRFTOKEN=token)


@pytest.mark.srs("AT-SQ-35d", "FR-SQ-56b")
@pytest.mark.srs("FR-SQ-54a", "FR-SQ-55", "FR-SQ-56")
def test_mystery_config_authoring_rbac_approval_and_version_isolation(world):
    lvl = _make_level(world, reward_coins=50)
    # FR-SQ-54a: Mystery levels are strictly separate from Typing tiers.
    assert {t["code"] for t in call(signed_in(world.admin), "GET", MYSTERY_LEVELS).json()["levels"]} == {
        "MYSTERY_L1"
    }
    assert "MYSTERY_L1" not in {
        t["code"] for t in call(signed_in(world.admin), "GET", f"{ADMIN}/tiers").json()["results"]
    }

    # SQM cannot set level reward_coins or daily_limit (SQB-3).
    r_sqm_lvl = call(
        signed_in(world.sqm),
        "POST",
        MYSTERY_LEVELS,
        {"code": "MYSTERY_L2", "label": "L2", "reward_coins": 25},
    )
    assert r_sqm_lvl.status_code == 403

    # Coin Manager can create and edit own DRAFT, cannot edit another author's DRAFT or approve/activate.
    cm1 = person(Role.COIN_MANAGER)
    cm2 = person(Role.COIN_MANAGER)
    c1 = call(
        signed_in(cm1),
        "POST",
        MYSTERY_ADMIN,
        {
            "festival_day": 1,
            "title": "CM1 Draft",
            "description": "Draft body",
            "level_id": lvl["id"],
            "opens_local": "09:00",
            "closes_local": "17:00",
            "activity_kind": "CLUE",
            "expected_answer": "Alpha42",
            "coin_reward": 50,
            "attempt_limit": 2,
        },
    )
    assert c1.status_code == 201
    cfg = c1.json()["config"]
    assert "expected_answer" not in cfg and "expected_answer_digest" not in cfg

    # Another Coin Manager cannot edit or submit cm1's draft.
    assert (
        call(
            signed_in(cm2), "PATCH", f"{MYSTERY_ADMIN}/{cfg['ref']}", {"version": 1, "title": "Steal"}
        ).status_code
        == 403
    )
    assert (
        call(signed_in(cm2), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/submit", {"version": 1}).status_code
        == 403
    )

    # Submitting & Admin reject -> back to DRAFT with mandatory reason -> resubmit -> Admin approve -> SQM activate.
    assert (
        call(signed_in(cm1), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/submit", {"version": 1}).status_code
        == 200
    )
    assert (
        call(signed_in(cm1), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/approve", {"version": 1}).status_code
        == 403
    )
    assert (
        call(
            signed_in(world.sqm), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/approve", {"version": 1}
        ).status_code
        == 403
    )
    assert (
        call(
            signed_in(world.sqm), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/activate", {"version": 1}
        ).status_code
        == 409
    )

    # Reject requires reason; returns to DRAFT cleanly.
    assert (
        call(
            signed_in(world.admin),
            "POST",
            f"{MYSTERY_ADMIN}/{cfg['ref']}/reject",
            {"version": 1, "reason": ""},
        ).status_code
        == 400
    )
    rej = call(
        signed_in(world.admin),
        "POST",
        f"{MYSTERY_ADMIN}/{cfg['ref']}/reject",
        {"version": 1, "reason": "Clarify hint"},
    )
    assert rej.status_code == 200 and rej.json()["config"]["state"] == "DRAFT"

    # Author updates draft (bumps version 1 -> 2) and resubmits; the snapshot is taken at approval (MQ-03).
    upd = call(
        signed_in(cm1), "PATCH", f"{MYSTERY_ADMIN}/{cfg['ref']}", {"version": 1, "title": "CM1 Draft v2"}
    )
    assert upd.status_code == 200 and upd.json()["config"]["version"] == 2
    assert MysteryQuestConfigVersion.objects.filter(config__ref=cfg["ref"]).count() == 0

    assert (
        call(signed_in(cm1), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/submit", {"version": 2}).status_code
        == 200
    )
    assert (
        call(
            signed_in(world.admin), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/approve", {"version": 2}
        ).status_code
        == 200
    )
    assert (
        call(
            signed_in(world.sqm), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/activate", {"version": 2}
        ).status_code
        == 200
    )

    assert MysteryQuestConfigVersion.objects.filter(config__ref=cfg["ref"]).count() == 1
    # MQ-03: any edit of an ACTIVE quest needs a reason and returns it to PENDING_APPROVAL.
    url = f"{MYSTERY_ADMIN}/{cfg['ref']}"
    assert (
        call(signed_in(cm1), "PATCH", url, {"version": 2, "coin_reward": 99, "reason": "Try"}).status_code
        == 403
    )
    assert call(signed_in(world.admin), "PATCH", url, {"version": 2, "coin_reward": 99}).status_code == 400
    # An attempt at v2 first, then an edit to v3 with reward=120.
    p1 = world.registered()
    ans = call(signed_in(p1), "POST", MYSTERY_ANSWER, {"answer": "wrong"})
    assert ans.status_code == 201 and ans.json()["matched"] is False
    att = Attempt.objects.get(ref=ans.json()["attempt_ref"])
    assert att.mystery_config_version.version == 2
    assert att.mystery_config_version.snapshot["coin_reward"] == 50

    edited = call(signed_in(world.sqm), "PATCH", url, {"version": 2, "coin_reward": 120, "reason": "Bump"})
    assert edited.status_code == 200 and edited.json()["config"]["version"] == 3
    assert edited.json()["config"]["state"] == "PENDING_APPROVAL"
    p2 = world.registered()
    # Not offered until the Admin approves the new version (FR-SQ-56a).
    assert call(signed_in(p2), "POST", MYSTERY_ANSWER, {"answer": "alpha42"}).status_code == 409
    assert call(signed_in(world.admin), "POST", f"{url}/approve", {"version": 3}).status_code == 200
    assert call(signed_in(world.sqm), "POST", f"{url}/activate", {"version": 3}).status_code == 200
    win = call(signed_in(p2), "POST", MYSTERY_ANSWER, {"answer": "alpha42"})
    assert win.status_code == 201 and win.json()["matched"] is True and win.json()["reward_coins"] == 120
    # v2 attempt snapshot untouched!
    att.refresh_from_db()
    assert att.mystery_config_version.snapshot["coin_reward"] == 50


@pytest.mark.srs("AT-SQ-33", "AT-SQ-34")
@pytest.mark.srs("AT-SQ-51", "AT-SQ-52", "AT-SQ-53", "FR-SQ-56a", "FR-SQ-58", "FR-DATA-11a", "FR-DATA-11c")
def test_zero_oracle_window_unapproved_ineligible_and_zero_answer_leak(world, at, caplog):
    lvl = _make_level(world, reward_coins=80)
    secret = "Saffron Compass77"
    p_reg = world.registered()
    p_unreg = person(Role.PARTICIPANT)
    p_susp = world.registered()
    p_susp.state = AccountState.SUSPENDED
    p_susp.save(update_fields=["state"])

    # Create DRAFT -> PENDING -> APPROVED (not yet ACTIVE)
    cfg = _create_submit_approve_activate(
        world,
        level_id=lvl["id"],
        day=1,
        activity_kind="CLUE",
        expected_answer=secret,
        opens_local="11:00",
        closes_local="16:00",
        activate=False,
    )
    # 1. APPROVED but NOT ACTIVE -> identical {"available": False}
    assert call(signed_in(p_reg), "GET", MYSTERY_TODAY).json() == {"ok": True, "available": False}
    assert call(signed_in(p_unreg), "GET", MYSTERY_TODAY).json() == {"ok": True, "available": False}

    # Activate -> before opens_local (at 10:00 IST) -> identical {"available": False} (FR-SQ-58)
    assert (
        call(
            signed_in(world.sqm), "POST", f"{MYSTERY_ADMIN}/{cfg['ref']}/activate", {"version": 1}
        ).status_code
        == 200
    )
    before = call(signed_in(p_reg), "GET", MYSTERY_TODAY).json()
    assert before == {"ok": True, "available": False}
    assert call(signed_in(p_reg), "POST", MYSTERY_ANSWER, {"answer": secret}).status_code == 409

    # Move inside window [11:00, 16:00) -> unregistered & restricted still get {"available": False}
    at(1, 11, 30)
    assert call(signed_in(p_unreg), "GET", MYSTERY_TODAY).json() == {"ok": True, "available": False}
    assert call(signed_in(p_unreg), "POST", MYSTERY_ANSWER, {"answer": secret}).status_code == 409

    # Registered active participant sees card, NEVER expected_answer anywhere (AT-SQ-53)
    with caplog.at_level(logging.DEBUG):
        today = call(signed_in(p_reg), "GET", MYSTERY_TODAY)
        assert today.status_code == 200
        data = today.json()
        assert data["available"] is True
        assert data["quest"]["ref"] == cfg["ref"]
        assert secret not in today.text
        assert "expected_answer" not in today.text

        # Normalized answer match ("  saffron   compass77 ") -> REWARDED + audit zero secret
        sub = call(signed_in(p_reg), "POST", MYSTERY_ANSWER, {"answer": "  saffron   compass77 "})
        assert sub.status_code == 201 and sub.json()["matched"] is True and sub.json()["rewarded"] is True

    again = call(signed_in(p_reg), "POST", MYSTERY_ANSWER, {"answer": secret})
    assert again.status_code == 409 and again.json()["reason"] == "MYSTERY_ALREADY_SUBMITTED"
    assert Balance.objects.get(participant=p_reg).balance == 60  # MQ-07

    for rec in caplog.records:
        assert secret not in rec.getMessage()
    for log_row in AuditLog.objects.all():
        assert secret not in str(log_row.metadata)
        assert secret not in log_row.reason

    # At closes_local (16:00) -> closed -> {"available": False}
    at(1, 16, 0)
    assert call(signed_in(p_reg), "GET", MYSTERY_TODAY).json() == {"ok": True, "available": False}


@pytest.mark.srs("FR-SQ-55a", "FR-SQ-55d", "FR-SQ-43")
def test_photo_exif_strip_upload_guards_and_reviewer_vs_proctor_approval(world, at, monkeypatch):
    lvl = _make_level(world, reward_coins=40)
    _create_submit_approve_activate(
        world,
        level_id=lvl["id"],
        day=1,
        activity_kind="PHOTO",
        expected_answer=None,
        opens_local="09:00",
        closes_local="18:00",
        coin_reward=40,
        attempt_limit=3,
        evidence_constraints={"max_bytes": 1024 * 1024},
    )
    p = world.registered()
    p_api = signed_in(p)

    # Reject wrong mime / SVG / empty / oversized / wrong quest kind.
    assert (
        _post_photo(
            p_api, b"<svg><script/></svg>", filename="evil.svg", content_type="image/svg+xml"
        ).status_code
        == 400
    )
    assert _post_photo(p_api, b"", filename="empty.png").status_code == 400
    assert _post_photo(p_api, imgfx.png(), filename="p.png", field="file").status_code == 400
    assert call(p_api, "POST", MYSTERY_ANSWER, {"answer": "text"}).status_code == 400
    big = _post_photo(p_api, imgfx.png() + b"0" * (1024 * 1024))
    assert big.status_code == 413 and big.json()["reason"] == "FILE_TOO_LARGE"

    # Valid PNG carrying EXIF + GPSMARK -> EXIF/GPS stripped before storing on disk; attempt starts SUBMITTED (0 coins)!
    dirty = imgfx.png_with_text_and_exif()
    assert b"GPSMARK" in dirty and b"TEXTMARK" in dirty
    up = _post_photo(p_api, dirty, filename="gps.png")
    assert up.status_code == 201, up.content
    att_ref = up.json()["attempt_ref"]
    att = Attempt.objects.select_related("mystery_photo").get(ref=att_ref)
    assert att.state == AttemptState.SUBMITTED
    assert att.terminal_assigned_id is None
    assert not Balance.objects.filter(participant=p, balance__gt=0).exists()

    stored_bytes = files.read_verified(att.mystery_photo)
    assert (
        b"GPSMARK" not in stored_bytes and b"TEXTMARK" not in stored_bytes and b"XMPMARK" not in stored_bytes
    )

    # Proctor / Volunteer CANNOT review or approve PHOTO; Reviewer (SQM) approves -> REWARDED 40!
    assert (
        call(
            signed_in(world.volunteer),
            "POST",
            f"{LAB}/attempts/{att_ref}/review",
            {"decision": "APPROVE", "version": att.version},
        ).status_code
        == 403
    )
    bulk = call(signed_in(world.sqm), "POST", f"{LAB}/review/bulk-approve", {"attempts": [att_ref]})
    assert bulk.json()["results"][0]["status"] == "skipped"  # a photo is never approved unseen
    q = call(signed_in(world.sqm), "GET", f"{LAB}/review?quest_type=MYSTERY")
    assert q.status_code == 200 and [r["ref"] for r in q.json()["results"]] == [att_ref]
    rev = call(
        signed_in(world.sqm),
        "POST",
        f"{LAB}/attempts/{att_ref}/review",
        {"decision": "APPROVE", "version": att.version, "notes": "Clean photo"},
    )
    assert rev.status_code == 200 and rev.json()["attempt"]["state"] == "REWARDED"
    assert Balance.objects.get(participant=p).balance == 40
    assert verify.problems() == []

    # Shared participant upload limit: 429 past 10 an hour, 503 when the store is down (fail-closed).
    statuses = [_post_photo(p_api, imgfx.png()).status_code for _ in range(11)]
    assert statuses[-1] == 429

    class Down:
        def __getattr__(self, name):
            def fail(*args, **kwargs):
                raise ConnectionError("store down")

            return fail

    monkeypatch.setattr(throttles, "default_cache", Down())
    assert _post_photo(p_api, imgfx.png()).status_code == 503


@pytest.mark.srs("FR-SQ-55a", "FR-SQ-43", "FR-API-31a", "FR-API-31b")
def test_staff_verify_sponsor_booth_proctor_vs_reviewer_and_no_enumeration(world):
    lvl = _make_level(world, reward_coins=35)
    _create_submit_approve_activate(
        world,
        level_id=lvl["id"],
        day=1,
        activity_kind="SPONSOR_BOOTH",
        opens_local="09:00",
        closes_local="18:00",
        coin_reward=35,
        attempt_limit=2,
    )
    p = world.registered()
    # Volunteer with PROCTOR grant verifies via SAP ID -> SUBMITTED (0 coins, FR-SQ-43)!
    world.proctor(world.volunteer, scope_event=world.event)
    vol_api = signed_in(world.volunteer)

    # No user enumeration: unknown SAP & non-registered participant both return 409 NOT_REGISTERED identically.
    unreg = person(Role.PARTICIPANT, sap=True)
    r_unk = call(
        vol_api,
        "POST",
        MYSTERY_VERIFY,
        {"identifier_type": "sap_id", "identifier": "9999999999", "reason": "Booth"},
    )
    r_unreg = call(
        vol_api,
        "POST",
        MYSTERY_VERIFY,
        {"identifier_type": "sap_id", "identifier": unreg.sap_id, "reason": "Booth"},
    )
    assert r_unk.status_code == r_unreg.status_code == 409
    assert r_unk.json()["reason"] == r_unreg.json()["reason"] == "NOT_REGISTERED"

    # Volunteer cannot pass approve=True (FR-SQ-43)!
    assert (
        call(
            vol_api,
            "POST",
            MYSTERY_VERIFY,
            {"identifier_type": "sap_id", "identifier": p.sap_id, "reason": "Booth visit", "approve": True},
        ).status_code
        == 403
    )
    assert (
        call(
            vol_api,
            "POST",
            MYSTERY_VERIFY,
            {"identifier_type": "sap_id", "identifier": p.sap_id, "reason": ""},
        ).status_code
        == 400
    )

    v_res = call(
        vol_api,
        "POST",
        MYSTERY_VERIFY,
        {"identifier_type": "sap_id", "identifier": p.sap_id, "reason": "Booth B3 verified"},
    )
    assert v_res.status_code == 201 and v_res.json()["attempt"]["state"] == "SUBMITTED"
    assert not Balance.objects.filter(participant=p, balance__gt=0).exists()

    # SideQuest Manager verifies with QR + approve=True -> REWARDED 35!
    from apps.registrations import qr as reg_qr

    p2 = world.registered()

    registration = Registration.objects.get(event=world.event, participant=p2)
    token = reg_qr.payload(event_ref=world.event.ref, token=registration.qr_token)
    sqm_res = call(
        signed_in(world.sqm),
        "POST",
        MYSTERY_VERIFY,
        {"identifier_type": "qr", "identifier": token, "reason": "Booth B3 direct confirm", "approve": True},
    )
    assert sqm_res.status_code == 201
    assert sqm_res.json()["attempt"]["state"] == "REWARDED"
    assert Balance.objects.get(participant=p2).balance == 35


@pytest.mark.srs("NFR-SEC-8")
@pytest.mark.parametrize("identifier_type", ["qr", "sap_id"])
def test_staff_verification_by_scan_or_typed_identifier_is_rate_limited(world, identifier_type):
    """NFR-SEC-8 (QR scanning), SD-40: a verification looks a participant up, so it counts against the
    operator's lookup limit (plan I-10), before the identifier is resolved."""
    lvl = _make_level(world)
    _create_submit_approve_activate(world, level_id=lvl["id"], activity_kind="MANUAL")
    SideQuestSettings.objects.filter(pk=1).update(lookup_limit_per_window=2)
    admin = signed_in(world.admin)
    body = {"identifier_type": identifier_type, "identifier": "9999999999", "reason": "Seen"}
    for _ in range(2):  # unknown: the same refusal as an unregistered person
        assert call(admin, "POST", MYSTERY_VERIFY, body).status_code == 409
    limited = call(admin, "POST", MYSTERY_VERIFY, body)
    assert limited.status_code == 429 and limited.json()["code"] == "RATE_LIMITED", limited.content
    assert int(limited["Retry-After"]) > 0


@pytest.mark.srs("FR-SQ-55a", "FR-SQ-55c", "FR-SQ-57")
def test_session_attendance_hook_and_file_result_leaderboard_boundary(
    world, at, monkeypatch, django_capture_on_commit_callbacks
):
    lvl = _make_level(world, reward_coins=45)
    # Part 1: SESSION_ATTENDANCE quest on another LIVE event -> attendance check-in auto-awards once!
    target_ev = live_event("Workshop X")
    cfg_sess = _create_submit_approve_activate(
        world,
        level_id=lvl["id"],
        day=1,
        activity_kind="SESSION_ATTENDANCE",
        target_event_id=target_ev.pk,
        opens_local="09:00",
        closes_local="18:00",
        coin_reward=45,
        attempt_limit=2,
    )
    p = world.registered()
    registration = set_confirmed(p, target_ev)
    from apps.attendance import hooks
    from apps.attendance import service as att_service
    from apps.sidequest import mystery_verification

    # A real manual check-in delivers the hook. Its record time is the database clock, which is not a festival
    # day here, so the captured call is then replayed at a Day 1 instant.
    delivered = []
    monkeypatch.setattr(hooks, "_ON_RECORDED", [lambda **kwargs: delivered.append(kwargs)])
    with django_capture_on_commit_callbacks(execute=True):
        out = att_service.manual(
            actor_id=world.admin.pk,
            body={"event_id": target_ev.pk, "registration": registration.ref, "reason": "Scanner down"},
            session_key=None,
            correlation_id=uuid.uuid4(),
        )
    assert [(d["event_id"], d["participant_id"]) for d in delivered] == [(target_ev.pk, p.pk)]
    mystery_verification.on_session_attended(**(delivered[0] | {"attended_at": ist(1, 10, 0)}))
    assert out["outcome"] == "CHECKED_IN"
    mq_att = Attempt.objects.filter(participant=p, mystery_config__ref=cfg_sess["ref"]).first()
    assert mq_att is not None and mq_att.state == AttemptState.REWARDED
    assert Balance.objects.get(participant=p).balance == 45

    # Idempotent if hook re-invoked manually
    from apps.sidequest.mystery_verification import on_session_attended

    on_session_attended(
        registration_id=Registration.objects.get(event=target_ev, participant=p).pk,
        event_id=target_ev.pk,
        participant_id=p.pk,
        staff_id=world.admin.pk,
        attended_at=ist(1, 10, 5),
        correlation_id=uuid.uuid4(),
    )
    assert Attempt.objects.filter(participant=p, mystery_config__ref=cfg_sess["ref"]).count() == 1
    assert Balance.objects.get(participant=p).balance == 45

    # Retire Day 1 SESSION_ATTENDANCE and activate FILE_RESULT on Day 2 (proves LB-11 inclusion vs exclusion!)
    assert (
        call(
            signed_in(world.sqm), "POST", f"{MYSTERY_ADMIN}/{cfg_sess['ref']}/retire", {"version": 1}
        ).status_code
        == 200
    )
    # Day 1 settled excludes SESSION_ATTENDANCE (not FILE_IMPORT)
    settle_d1 = call(
        signed_in(world.sqm), "POST", f"{LAB}/days/1/settle", {"confirm_total": 0, "reason": "Day 1 close"}
    )
    assert settle_d1.status_code == 201 and settle_d1.json()["settlement"]["standing_count"] == 0

    at(2, 10, 0)
    cfg_file = _create_submit_approve_activate(
        world,
        level_id=lvl["id"],
        day=2,
        activity_kind="FILE_RESULT",
        opens_local="09:00",
        closes_local="18:00",
        coin_reward=55,
        attempt_limit=1,
    )
    p2 = world.registered()
    wb = make_xlsx(
        [
            [
                "handle",
                "unique_user_id",
                "name",
                "event",
                "day",
                "attempt_number",
                "tier",
                "accuracy",
                "time_taken",
                "score",
                "speed",
            ],
            [
                "p2handle",
                p2.unique_user_id,
                p2.full_name,
                world.event.ref,
                2,
                1,
                lvl["code"],
                "98.0",
                25,
                "120",
                "70",
            ],
        ]
    )
    from django.conf import settings as dj_settings

    adm = signed_in(world.admin)
    token = adm.client.cookies[dj_settings.CSRF_COOKIE_NAME].value
    imp = adm.client.post(
        f"{LAB}/mystery/{cfg_file['ref']}/import",
        {
            "file": SimpleUploadedFile(
                "results.xlsx",
                wb,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        HTTP_X_CSRFTOKEN=token,
        HTTP_IDEMPOTENCY_KEY="mystery-import-0001",
    )
    assert imp.status_code == 201, imp.content
    assert imp.json()["counts"].get("APPLIED") == 1
    f_att = Attempt.objects.get(participant=p2, mystery_config__ref=cfg_file["ref"])
    assert f_att.state == AttemptState.SUBMITTED and f_att.result_row_id is not None

    rev = call(
        signed_in(world.sqm),
        "POST",
        f"{LAB}/attempts/{f_att.ref}/review",
        {"decision": "APPROVE", "version": f_att.version},
    )
    assert rev.status_code == 200 and rev.json()["attempt"]["state"] == "REWARDED"
    assert Balance.objects.get(participant=p2).balance == 55

    # LB-11: FILE_RESULT Mystery attempt DOES appear in Day 2 leaderboard standings!
    boards = leaderboard.boards_for_day(day_number=2, viewer=world.sqm, staff_mode=True)["boards"]
    assert any(e["attempt_ref"] == f_att.ref for board in boards for e in board["entries"])
    assert verify.problems() == []


@pytest.mark.srs("AT-SQ-35b", "FR-SQ-55c")
def test_in_system_completion_is_reversible(world):
    lvl = _make_level(world, reward_coins=30)
    _create_submit_approve_activate(world, level_id=lvl["id"], coin_reward=30)
    p = world.registered()
    win = call(signed_in(p), "POST", MYSTERY_ANSWER, {"answer": "blueberry hill"})
    assert win.status_code == 201 and win.json()["rewarded"] is True
    attempt_ref = win.json()["attempt_ref"]
    world.proctor(world.volunteer, scope_event=world.event)
    flag = call(
        signed_in(world.volunteer),
        "POST",
        f"{LAB}/attempts/{attempt_ref}/flag",
        {"observation": "OTHER", "reason": "Answer shared"},
    )
    assert flag.status_code == 201, flag.content
    sqm = signed_in(world.sqm)
    dq = call(
        sqm,
        "POST",
        f"{LAB}/flags/{flag.json()['flag']['ref']}/resolve",
        {"resolution": "DISQUALIFY", "reason": "Confirmed"},
    )
    assert dq.status_code == 200, dq.content
    cm = person(Role.COIN_MANAGER)
    due = dq.json()["reversals_due"][0]["ref"]
    filed = call(signed_in(cm), "POST", f"{LAB}/reversals-due/{due}/file", {"reason": "Mystery DQ"})
    assert filed.status_code == 202, filed.content
    corrections.approve(
        actor_id=world.admin.pk,
        table=corrections.Kind.REVERSAL,
        ref=filed.json()["reversal_request_ref"],
        note="Confirmed",
        correlation_id=uuid.uuid4(),
    )
    assert Balance.objects.get(participant=p).balance == 0
    assert verify.problems() == []


@pytest.mark.srs("AT-SQ-35c", "FR-SQ-55d")
def test_flagged_staff_verification_is_not_approved_clean(world):
    lvl = _make_level(world, reward_coins=30)
    _create_submit_approve_activate(
        world, level_id=lvl["id"], activity_kind="PHYSICAL", coin_reward=30, attempt_limit=3
    )
    p = world.registered()
    world.proctor(world.volunteer, scope_event=world.event)
    vol = signed_in(world.volunteer)
    body = {"identifier_type": "sap_id", "identifier": p.sap_id, "reason": "Done"}
    first = call(vol, "POST", MYSTERY_VERIFY, body)
    assert first.status_code == 201, first.content
    attempt_ref = first.json()["attempt"]["ref"]
    assert call(vol, "POST", MYSTERY_VERIFY, body).status_code == 409  # one submission per quest
    flagged = call(
        vol, "POST", f"{LAB}/attempts/{attempt_ref}/flag", {"observation": "PHONE", "reason": "Helped"}
    )
    assert flagged.status_code == 201, flagged.content
    bulk = call(signed_in(world.sqm), "POST", f"{LAB}/review/bulk-approve", {"attempts": [attempt_ref]})
    assert bulk.json()["results"][0]["status"] == "skipped"
    assert Attempt.objects.get(ref=attempt_ref).state == AttemptState.FLAGGED
    assert not Balance.objects.filter(participant=p, balance__gt=0).exists()


@pytest.mark.srs("AT-SQ-35", "FR-SQ-55a", "FR-SQ-56")
def test_manual_kind_direct_approval_and_coin_manager_cannot_activate(world):
    lvl = _make_level(world, reward_coins=25)
    cfg = _create_submit_approve_activate(
        world, level_id=lvl["id"], activity_kind="MANUAL", coin_reward=25, activate=False
    )
    cm = person(Role.COIN_MANAGER)
    url = f"{MYSTERY_ADMIN}/{cfg['ref']}/activate"
    assert call(signed_in(cm), "POST", url, {"version": 1}).status_code == 403
    assert call(signed_in(world.sqm), "POST", url, {"version": 1}).status_code == 200
    p = world.registered()
    res = call(
        signed_in(world.admin),
        "POST",
        MYSTERY_VERIFY,
        {
            "identifier_type": "unique_user_id",
            "identifier": p.unique_user_id,
            "reason": "Seen",
            "approve": True,
        },
    )
    assert res.status_code == 201 and res.json()["attempt"]["state"] == "REWARDED", res.content
    assert Balance.objects.get(participant=p).balance == 25
    assert verify.problems() == []


def test_a_volunteer_without_a_grant_learns_nothing_about_an_identifier(world):
    lvl = _make_level(world)
    _create_submit_approve_activate(world, level_id=lvl["id"], activity_kind="MANUAL")
    p = world.registered()
    vol = signed_in(world.volunteer)
    for sap in (p.sap_id, "9999999999"):
        res = call(
            vol, "POST", MYSTERY_VERIFY, {"identifier_type": "sap_id", "identifier": sap, "reason": "x"}
        )
        assert res.status_code == 403, res.content


def _file_quest(world):
    lvl = _make_level(world, reward_coins=20)
    return _create_submit_approve_activate(
        world, level_id=lvl["id"], activity_kind="FILE_RESULT", coin_reward=20, attempt_limit=1
    )


def test_two_rows_sharing_a_handle_do_not_strand_the_second_participant(world):
    from apps.sidequest import importing, mystery, mystery_verification
    from apps.sidequest.sources import ExcelSource

    cfg = _file_quest(world)
    first, second = world.registered(), world.registered()
    header = ["handle", "unique_user_id", "name", "event", "day", "attempt_number", "tier", "accuracy",
              "time_taken", "score", "speed"]  # fmt: skip
    rows = [
        [
            "samehandle",
            p.unique_user_id,
            p.full_name,
            world.event.ref,
            1,
            1,
            "MYSTERY_L1",
            "98.0",
            25,
            "1",
            "1",
        ]
        for p in (first, second)
    ]
    report = mystery_verification.import_mystery_results(
        ExcelSource(io.BytesIO(make_xlsx([header, *rows]))),
        quest_ref=cfg["ref"],
        actor_id=world.admin.pk,
        idempotency_key="mystery-shared-handle-1",
        correlation_id=uuid.uuid4(),
    )
    assert isinstance(report, importing.ImportReport)
    attempt = Attempt.objects.get(participant=first)
    assert attempt.result_row_id is not None  # the first row was applied
    pk = attempt.mystery_config_id
    assert not Attempt.objects.filter(participant=second).exists()
    assert not mystery.has_submission(second.pk, pk)


def test_a_lab_session_cannot_be_opened_for_the_mystery_activity(world):
    cfg = _file_quest(world)
    activity_id = MysteryQuestConfig.objects.get(ref=cfg["ref"]).activity_id
    with pytest.raises(ApiError) as refused:
        configuration.open_session(
            actor=world.admin, activity_id=activity_id, day_number=1, label="x", correlation_id=uuid.uuid4()
        )
    assert refused.value.status == 400


def test_reconcile_repairs_a_missed_attendance_even_after_retirement(world, monkeypatch):
    from apps.attendance import hooks
    from apps.attendance import service as att_service
    from apps.sidequest import clock, mystery_verification

    assert mystery_verification.on_session_attended in hooks._ON_RECORDED  # registered at startup
    target = live_event("Workshop R")
    lvl = _make_level(world, reward_coins=15)
    # An attendance record cannot be dated ahead of the database clock, so Day 1 is today for this test.
    today = timezone.localdate()
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=today, festival_end_date=today + timedelta(days=2)
    )
    monkeypatch.setattr(clock, "instant", timezone.now)
    cfg = _create_submit_approve_activate(
        world, level_id=lvl["id"], activity_kind="SESSION_ATTENDANCE", target_event_id=target.pk,
        coin_reward=15, opens_local="00:00", closes_local="23:59",
    )  # fmt: skip
    p = world.registered()
    registration = set_confirmed(p, target)
    # The check-in commits; its post-commit callback never runs (the missed hook).
    att_service.manual(
        actor_id=world.admin.pk,
        body={"event_id": target.pk, "registration": registration.ref, "reason": "Scanner down"},
        session_key=None,
        correlation_id=uuid.uuid4(),
    )
    url = f"{MYSTERY_ADMIN}/{cfg['ref']}/retire"
    assert call(signed_in(world.sqm), "POST", url, {"version": 1}).status_code == 200
    for expected in ("checked=1 completed=1 failed=0", "checked=0 completed=0 failed=0"):
        out = io.StringIO()
        call_command("sidequest_mystery_reconcile", stdout=out)
        assert out.getvalue().strip() == expected
    assert Balance.objects.get(participant=p).balance == 15


# --- Owner decisions of 17 December 2026 ----------------------------------------------------------------


def test_a_coin_manager_reads_only_their_own_proposals(world):
    lvl = _make_level(world, reward_coins=25)
    mine, other = signed_in(person(Role.COIN_MANAGER)), signed_in(person(Role.COIN_MANAGER))
    theirs = _create_submit_approve_activate(
        world, level_id=lvl["id"], activity_kind="MANUAL", coin_reward=25, activate=False
    )
    created = call(
        mine,
        "POST",
        MYSTERY_ADMIN,
        {
            "festival_day": 2,
            "title": "My proposal",
            "description": "A booth task.",
            "level_id": lvl["id"],
            "opens_local": "09:00",
            "closes_local": "18:00",
            "activity_kind": "MANUAL",
            "coin_reward": 25,
        },
    )
    assert created.status_code == 201, created.content
    ref = created.json()["config"]["ref"]

    assert [c["ref"] for c in mine.get(MYSTERY_ADMIN).json()["configs"]] == [ref]
    assert other.get(MYSTERY_ADMIN).json()["configs"] == []
    assert mine.get(f"{MYSTERY_ADMIN}/{ref}").status_code == 200
    for client, hidden in ((mine, theirs["ref"]), (other, ref)):
        assert client.get(f"{MYSTERY_ADMIN}/{hidden}").status_code == 404
    for reader in (world.admin, world.sqm):
        listed = {c["ref"] for c in signed_in(reader).get(MYSTERY_ADMIN).json()["configs"]}
        assert listed == {ref, theirs["ref"]}


@pytest.mark.parametrize("role", [Role.PARTICIPANT, Role.EVENT_COORDINATOR, Role.VOLUNTEER, Role.VENDOR])
def test_no_other_role_reads_mystery_proposals(world, role):
    cfg = _file_quest(world)
    api = signed_in(person(role))
    for url in (MYSTERY_ADMIN, f"{MYSTERY_ADMIN}/{cfg['ref']}"):
        assert api.get(url).status_code == 403


def test_the_verify_route_takes_no_quest_ref(world):
    """ED-42: one quest is active per day."""
    body = {"identifier_type": "sap_id", "identifier": "70000001", "reason": "Booth", "quest_ref": "x"}
    response = call(signed_in(world.admin), "POST", MYSTERY_VERIFY, body)
    assert response.status_code == 400 and "quest_ref" in response.content.decode()


def test_a_vendor_cannot_confirm_a_booth_visit(world):
    """MQ-C1 (ED-C16 item 4): no quest is tied to a Vendor's stall, so a Vendor confirms none."""
    lvl = _make_level(world, reward_coins=25)
    _create_submit_approve_activate(world, level_id=lvl["id"], activity_kind="SPONSOR_BOOTH", coin_reward=25)
    p = world.registered()
    body = {"identifier_type": "sap_id", "identifier": p.sap_id, "reason": "Booth visit"}
    for extra in ({}, {"approve": True}):
        response = call(signed_in(person(Role.VENDOR)), "POST", MYSTERY_VERIFY, body | extra)
        assert response.status_code == 403
    assert not Attempt.objects.filter(participant=p).exists()


@pytest.mark.srs("AT-SEC-06", "AT-SEC-07")
def test_a_mystery_photo_is_stored_under_a_generated_name_and_executables_are_refused(
    world, settings, private_media
):
    lvl = _make_level(world, reward_coins=40)
    _create_submit_approve_activate(
        world,
        level_id=lvl["id"],
        day=1,
        activity_kind="PHOTO",
        expected_answer=None,
        opens_local="09:00",
        closes_local="18:00",
        coin_reward=40,
        attempt_limit=3,
        evidence_constraints={"max_bytes": 1024 * 1024},
    )
    p = world.registered()
    api = signed_in(p)

    def on_disk() -> list:
        base = pathlib.Path(settings.PRIVATE_MEDIA_ROOT)
        return [f for f in base.rglob("*") if f.is_file() and "MYSTERY_PHOTO" in f.parts]

    for data in (
        b"MZ\x90\x00\x03\x00synthetic-executable",
        b"\x7fELF\x02\x01\x01\x00synthetic-executable",
        b"#!/bin/sh\necho synthetic\n",
        b"<?php echo 'synthetic'; ?>",
    ):
        refused = _post_photo(api, data, filename="proof.png", content_type="image/png")
        assert refused.status_code == 400, refused.content
    assert on_disk() == [] and not StoredFile.objects.filter(purpose="MYSTERY_PHOTO").exists()

    done = _post_photo(
        api,
        imgfx.png() + b"<?php echo 'SCRIPTMARK'; ?>",
        filename="UPLOADNAME.php",
        content_type="application/x-httpd-php",
    )

    assert done.status_code == 201, done.content
    stored = StoredFile.objects.get(purpose="MYSTERY_PHOTO")
    assert re.fullmatch(r"MYSTERY_PHOTO/[0-9a-f]{32}\.png", stored.storage_name)
    (path,) = on_disk()
    assert path.name == stored.storage_name.split("/")[1]
    assert "uploadname" not in str(path).lower() and b"SCRIPTMARK" not in path.read_bytes()
    assert "uploadname" not in done.content.decode().lower()
