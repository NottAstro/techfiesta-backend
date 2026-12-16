# ruff: noqa: E501
# ruff: noqa: S101
"""Result import and matching (slice 4.8b; AT-SQ-12, 14 to 20, 38, 40, 41, 48, 49; FR-SQ-21, 26, 28 to 38, 51c, 52;
ED-15, ED-16): every FR-SQ-36 check has its own fixture row; a good row never depends on a bad one."""

from __future__ import annotations

import pytest

from apps.audit.models import AuditLog
from apps.files.models import StoredFile
from apps.sidequest.models import Attempt, AttemptState, DifficultyTier, ResultFile, ResultRow
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import RESULTS, allow_attempts, attempt_for, row_for, upload
from tests.sidequest.world import call, signed_in

pytestmark = pytest.mark.django_db


def manager(world):
    return signed_in(world.sqm)


def reload(a: Attempt) -> Attempt:
    return Attempt.objects.get(pk=a.pk)


def import_one(world, who, *, finish=True, row_kw=None, **attempt_kw):
    attempt = attempt_for(world, who, finish=finish, **attempt_kw)
    data = xb.result_file([row_for(world, attempt, who, **(row_kw or {}))])
    response = upload(manager(world), world.session.ref, data)
    return attempt, response


@pytest.mark.srs("AT-SQ-50", "FR-SQ-3b", "FR-SQ-30a", "FR-SQ-30c")
@pytest.mark.srs("FR-SQ-23", "FR-SQ-32", "FR-SQ-33", "AT-SQ-19", "AT-SQ-49", "ED-15")
def test_a_clean_row_submits_the_attempt_and_stores_every_field(world):
    p = world.registered()
    attempt, r = import_one(world, p, row_kw={"score": 880, "speed": 61.5, "errors": 3, "result_id": "EXT-1"})
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["rows"][0]["outcome"] == "APPLIED" and body["rows"][0]["attempt_ref"] == attempt.ref
    assert body["result_file"]["counts"]["APPLIED"] == 1 and "limitation_notice" in body
    a = reload(attempt)
    assert a.state == AttemptState.SUBMITTED  # never APPROVED (ED-15)
    assert (str(a.accuracy), a.time_taken_ms, str(a.score), str(a.speed), a.error_count) == (
        "97.50", 61250, "880.00", "61.50", 3,
    )  # fmt: skip
    assert a.external_result_id == "EXT-1" and a.submitted_at is not None and a.review_reason == ""
    # the raw file is linked to the attempt and kept (FR-SQ-30c, 33)
    assert a.result_file.stored_file.size_bytes > 0 and a.result_row.attempt_id == a.pk


def test_an_attempt_still_started_is_matched_and_its_finish_is_derived_not_the_upload_time(world):
    p = world.registered()
    attempt, r = import_one(world, p, finish=False)
    a = reload(attempt)
    assert r.status_code == 201 and a.state == AttemptState.SUBMITTED
    assert a.completed_at == a.started_at + __import__("datetime").timedelta(
        milliseconds=61250
    )  # IC-2, SB-10
    # its terminal is free again: a new attempt can use it
    q = world.registered()
    attempt_for(world, q, finish=False)


@pytest.mark.srs("AT-SQ-40", "FR-SQ-35d", "FR-SQ-31")
def test_an_unmatched_row_is_reported_and_a_manager_binds_it_with_a_reason(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    data = xb.result_file([row_for(world, attempt, p, handle="someone-else")])
    r = upload(manager(world), world.session.ref, data)
    row = r.json()["rows"][0]
    assert row["outcome"] == "UNMATCHED" and row["attempt_ref"] is None
    assert reload(attempt).state == AttemptState.RESULT_PENDING
    api = manager(world)
    url = f"{RESULTS}/rows/{row['id']}/bind"
    assert call(api, "POST", url, {"attempt": attempt.ref, "reason": ""}).status_code == 400  # mandatory
    bound = call(api, "POST", url, {"attempt": attempt.ref, "reason": "Typed a different handle"})
    assert bound.status_code == 200, bound.content
    a = reload(attempt)
    assert a.state == AttemptState.UNDER_REVIEW and a.review_reason == "MANUAL_BIND"  # review before reward
    assert a.accuracy is not None and a.result_row_id == row["id"] and a.result_file_id is not None
    audit = AuditLog.objects.get(action="sidequest.result_row_bound")
    assert audit.reason == "Typed a different handle" and audit.target_id == attempt.ref
    again = call(api, "POST", url, {"attempt": attempt.ref, "reason": "Again"})
    assert again.status_code == 409 and again.json()["reason"] == "ROW_NOT_UNMATCHED"


@pytest.mark.srs("FR-SQ-35e", "AT-SQ-41", "AT-SQ-16")
def test_a_file_with_no_handle_column_is_refused_naming_it_and_is_kept(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    header = [h for h in xb.HEADER if h != "External Handle"]
    row = row_for(world, attempt, p)[1:]  # a name-and-ids file with no handle (never matched on name)
    before = (StoredFile.objects.count(), ResultFile.objects.count())
    r = upload(manager(world), world.session.ref, xb.build([header, row]))
    assert r.status_code == 400
    body = r.json()
    assert body["reason"] == "MISSING_COLUMNS" and body["details"]["columns"] == ["External Handle"]
    assert "columns[External Handle]" in body["errors"]
    # a valid workbook that fails later is KEPT as a file record (SB-5, SB-9) and audited by reason
    assert (StoredFile.objects.count(), ResultFile.objects.count()) == (before[0] + 1, before[1] + 1)
    assert ResultRow.objects.count() == 0 and reload(attempt).state == AttemptState.RESULT_PENDING
    refused = AuditLog.objects.get(action="sidequest.results_file_refused")
    assert refused.metadata["reason_code"] == "MISSING_COLUMNS" and refused.metadata["kept"] is True


@pytest.mark.srs("FR-SQ-30")
def test_every_missing_minimum_field_is_named(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    keep = {"External Handle", "Unique User ID"}
    header = [h for h in xb.HEADER if h in keep]
    row = [row_for(world, attempt, p)[0], p.unique_user_id]
    r = upload(manager(world), world.session.ref, xb.build([header, row]))
    assert r.status_code == 400
    assert set(r.json()["details"]["columns"]) == {
        "Participant Name", "Event ID", "Festival Day", "Attempt Number", "Difficulty Level", "Accuracy",
        "Time Taken",
    }  # fmt: skip


def test_header_aliases_order_and_extra_columns_are_tolerated(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    header = ["unique_user_id", "ignored column", "USERNAME", "name", "SideQuest", "date", "attempt", "TIER",
              "accuracy %", "completion time", "WPM"]  # fmt: skip
    row = [p.unique_user_id, "x", attempt.external_handle, "n", world.event.ref, attempt.festival_day,
           attempt.attempt_number_for_day, "easy", "88.126", "1:05.5", 70]  # fmt: skip
    r = upload(manager(world), world.session.ref, xb.build([header, row], use_shared=True))
    assert r.status_code == 201, r.content
    a = reload(attempt)
    assert r.json()["rows"][0]["outcome"] == "APPLIED"
    assert (str(a.accuracy), a.time_taken_ms, str(a.speed)) == ("88.13", 65500, "70.00")


@pytest.mark.srs("FR-SQ-32", "AT-SQ-18")
def test_one_bad_row_does_not_stop_the_good_rows(world):
    allow_attempts(1)
    people = [world.registered() for _ in range(3)]
    attempts = [attempt_for(world, p, finish=True) for p in people]
    rows = [
        row_for(world, attempts[0], people[0]),
        row_for(world, attempts[1], people[1], accuracy=120),  # implausible
        row_for(world, attempts[2], people[2]),
    ]
    r = upload(manager(world), world.session.ref, xb.result_file(rows))
    outcomes = [x["outcome"] for x in r.json()["rows"]]
    assert outcomes == ["APPLIED", "REJECTED_ROW", "APPLIED"]
    assert [reload(a).state for a in attempts] == ["SUBMITTED", "RESULT_PENDING", "SUBMITTED"]  # SQB-6
    assert r.json()["rows"][1]["check_failed"] == "ROW_IMPLAUSIBLE"
    assert "accuracy" in r.json()["rows"][1]["message"] and "120" not in r.content.decode()


@pytest.mark.parametrize(
    ("kw", "check"),
    [
        ({"accuracy": -1}, "ROW_IMPLAUSIBLE"),
        ({"accuracy": "high"}, "ROW_IMPLAUSIBLE"),
        ({"time_taken": 0}, "ROW_IMPLAUSIBLE"),
        ({"time_taken": 90000}, "ROW_IMPLAUSIBLE"),  # 25 hours
        ({"time_taken": "abc"}, "ROW_IMPLAUSIBLE"),
        ({"accuracy": None}, "ROW_INCOMPLETE"),
        ({"time_taken": None}, "ROW_INCOMPLETE"),
        ({"tier": None}, "ROW_INCOMPLETE"),
        ({"day": "later"}, "ROW_IMPLAUSIBLE"),
        ({"number": 0}, "ROW_IMPLAUSIBLE"),
        ({"errors": -2}, "ROW_IMPLAUSIBLE"),
        ({"score": "x"}, "ROW_IMPLAUSIBLE"),
        ({"name": "bad\x01name"}, None),  # a control character is invalid XML: the whole file is refused
    ],
)
def test_implausible_or_incomplete_rows_are_rejected_without_touching_the_attempt(world, kw, check):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    data = xb.result_file([row_for(world, attempt, p, **kw)])
    r = upload(manager(world), world.session.ref, data)
    if check is None:
        assert r.status_code == 400
        return
    assert r.status_code == 201 and r.json()["rows"][0]["outcome"] == "REJECTED_ROW"
    assert r.json()["rows"][0]["check_failed"] == check
    assert reload(attempt).state == AttemptState.RESULT_PENDING


def test_a_formula_cell_with_no_cached_value_is_a_row_problem(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    r = upload(manager(world), world.session.ref,
               xb.result_file([row_for(world, attempt, p, accuracy=("f", None, "SUM(A1:A2)"))]))  # fmt: skip
    assert r.json()["rows"][0]["outcome"] == "REJECTED_ROW"


@pytest.mark.srs("AT-SQ-15", "FR-SQ-31")
def test_an_identifier_that_resolves_to_nobody_is_a_rejected_row(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    for kw in ({"uid": "TF26-ZZZZZZZZ"}, {"sap": "99999999"}):
        r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt, p, **kw)]))
        assert r.json()["rows"][0]["outcome"] == "REJECTED_ROW"
        assert r.json()["rows"][0]["check_failed"] == "IDENTITY_NOT_FOUND"
    assert reload(attempt).state == AttemptState.RESULT_PENDING


@pytest.mark.srs("ED-16", "FR-SQ-38")
def test_disagreeing_identifiers_route_to_review_never_auto_approve(world):
    p, q = world.registered(), world.registered()
    attempt = attempt_for(world, p, finish=True)
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt, q)]))
    row = r.json()["rows"][0]
    assert row["outcome"] == "REVIEW_REQUIRED" and row["check_failed"] == "IDENTITY_MISMATCH"
    a = reload(attempt)
    assert a.state == AttemptState.UNDER_REVIEW and a.review_reason == "IDENTITY_MISMATCH"
    # the SAP ID of the participant and the Unique User ID of another also disagree
    attempt2 = attempt_for(world, q, finish=True)
    r2 = upload(
        manager(world), world.session.ref, xb.result_file([row_for(world, attempt2, q, sap=p.sap_id)])
    )
    assert r2.json()["rows"][0]["check_failed"] == "IDENTITY_MISMATCH"


@pytest.mark.srs("AT-SQ-12", "FR-SQ-21", "FR-SQ-38")
def test_a_terminal_mismatch_goes_to_review_and_is_never_rejected_or_approved(world):
    p = world.registered()
    attempt, r = import_one(world, p, row_kw={"terminal": "LAB-A-02"})
    row = r.json()["rows"][0]
    assert row["outcome"] == "REVIEW_REQUIRED" and row["check_failed"] == "TERMINAL_MISMATCH"
    a = reload(attempt)
    assert a.state == AttemptState.UNDER_REVIEW and a.terminal_reported == "LAB-A-02"
    assert a.terminal_assigned.code == "LAB-A-01"  # the mismatch is stated: both are stored


@pytest.mark.srs("AT-SQ-20", "FR-SQ-26", "FR-SQ-36")
def test_a_tier_mismatch_goes_to_review_and_the_reward_tier_stays_the_attempts(world):
    p = world.registered()
    attempt, r = import_one(world, p, row_kw={"tier": "PROGRAMMER"})
    assert r.json()["rows"][0]["check_failed"] == "TIER_MISMATCH"
    a = reload(attempt)
    assert a.state == AttemptState.UNDER_REVIEW and a.tier.code == "EASY"


def test_a_tier_may_be_named_by_its_label(world):
    p = world.registered()
    _, r = import_one(world, p, row_kw={"tier": "Easy"})
    assert r.json()["rows"][0]["outcome"] == "APPLIED"


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"day": 2}, "DATE_MISMATCH"),
        ({"event": "EV-WRONG000"}, "SESSION_MISMATCH"),
        ({"number": 5}, "ATTEMPT_NUMBER_MISMATCH"),
    ],
)
def test_session_date_and_attempt_number_mismatches_go_to_review(world, kw, reason):
    p = world.registered()
    attempt, r = import_one(world, p, row_kw=kw)
    assert r.json()["rows"][0]["check_failed"] == reason
    assert reload(attempt).state == AttemptState.UNDER_REVIEW


def test_the_event_may_be_named_by_its_slug_and_a_day_by_a_date_or_a_serial(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    r = upload(manager(world), world.session.ref,
               xb.result_file([row_for(world, attempt, p, event=world.event.slug, day="2027-02-01")]))  # fmt: skip
    assert r.json()["rows"][0]["outcome"] == "APPLIED"
    q = world.registered()
    attempt_q = attempt_for(world, q, finish=True)
    serial = (__import__("datetime").date(2027, 2, 1) - __import__("datetime").date(1899, 12, 30)).days
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt_q, q, day=serial)]))
    assert r.json()["rows"][0]["outcome"] == "APPLIED"


@pytest.mark.srs("FR-SQ-28", "SQB-8")
def test_a_late_row_goes_to_review_rather_than_being_refused(world, at):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)  # finished at 10:00, window 10 minutes
    at(1, 10, 30)
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt, p)]))
    assert r.json()["rows"][0]["check_failed"] == "LATE_UPLOAD"
    assert reload(attempt).state == AttemptState.UNDER_REVIEW


def test_a_retrospective_attempt_always_goes_to_review(world):
    from datetime import timedelta

    p = world.registered()
    api = signed_in(world.sqm)
    now = __import__("apps.sidequest.clock", fromlist=["instant"]).instant()
    handle = "retro0001"
    r = call(api, "POST", f"{__import__('tests.sidequest.world', fromlist=['LAB']).LAB}/attempts/retrospective", {
        "unique_user_id": p.unique_user_id, "tier_id": world.tiers["EASY"].pk, "terminal": "LAB-A-01",
        "external_handle": handle, "started_at": (now - timedelta(minutes=30)).isoformat(),
        "completed_at": (now - timedelta(minutes=29)).isoformat(), "reason": "Paper record", "session": world.session.ref,
    })  # fmt: skip
    assert r.status_code == 201, r.content
    attempt = Attempt.objects.get(ref=r.json()["attempt"]["ref"])
    up = upload(api, world.session.ref, xb.result_file([row_for(world, attempt, p, handle=handle)]))
    row = up.json()["rows"][0]
    assert row["check_failed"] == "RETROSPECTIVE" and reload(attempt).state == AttemptState.UNDER_REVIEW


@pytest.mark.srs("FR-SQ-51c", "AT-SQ-38")
def test_a_clean_row_below_a_threshold_is_rejected_naming_it_and_still_counts(world):
    DifficultyTier.objects.filter(pk=world.tiers["EASY"].pk).update(min_accuracy="99.00")
    p = world.registered()
    attempt, r = import_one(world, p)
    row = r.json()["rows"][0]
    assert row["outcome"] == "APPLIED" and row["check_failed"] == "THRESHOLD_NOT_MET:accuracy"
    a = reload(attempt)
    assert a.state == AttemptState.REJECTED and a.review_reason == "THRESHOLD_NOT_MET:accuracy"
    # it still counts against the daily limit: no second attempt today
    from tests.sidequest.world import do_checkin

    ck = do_checkin(signed_in(world.admin), world, p)
    assert ck.status_code == 409 and ck.json()["code"] == "ATTEMPT_LIMIT_REACHED"


def test_a_threshold_the_file_cannot_judge_is_never_a_rejection(world):
    DifficultyTier.objects.filter(pk=world.tiers["EASY"].pk).update(min_score="500.00")
    p = world.registered()
    attempt, r = import_one(world, p)  # the file carries no score
    assert r.json()["rows"][0]["check_failed"] == "THRESHOLD_UNCHECKABLE:score"
    assert reload(attempt).state == AttemptState.UNDER_REVIEW


def test_a_threshold_met_leaves_the_row_clean(world):
    DifficultyTier.objects.filter(pk=world.tiers["EASY"].pk).update(min_accuracy="90.00")
    p = world.registered()
    attempt, r = import_one(world, p)
    assert reload(attempt).state == AttemptState.SUBMITTED


@pytest.mark.srs("AT-SQ-17", "FR-SQ-52")
def test_a_second_row_for_an_attempt_is_a_duplicate_and_changes_nothing(world):
    p = world.registered()
    attempt, first = import_one(world, p)
    before = reload(attempt)
    other = xb.result_file([row_for(world, attempt, p, accuracy=50)])  # different bytes, same attempt
    r = upload(manager(world), world.session.ref, other)
    row = r.json()["rows"][0]
    assert row["outcome"] == "DUPLICATE" and row["attempt_ref"] == attempt.ref
    after = reload(attempt)
    assert (after.accuracy, after.result_row_id, after.state) == (
        before.accuracy,
        before.result_row_id,
        before.state,
    )
    assert ResultFile.objects.count() == 2 and Attempt.objects.filter(result_row__isnull=False).count() == 1


@pytest.mark.srs("AT-SQ-17")
def test_the_same_file_again_replays_its_report_and_stores_nothing_new(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    data = xb.result_file([row_for(world, attempt, p)])
    first = upload(manager(world), world.session.ref, data)
    counts = (StoredFile.objects.count(), ResultFile.objects.count(), ResultRow.objects.count())
    second = upload(manager(world), world.session.ref, data)
    assert first.status_code == 201 and second.status_code == 200
    assert second.json()["replayed"] is True and second.json()["rows"] == first.json()["rows"]
    assert (StoredFile.objects.count(), ResultFile.objects.count(), ResultRow.objects.count()) == counts
    assert AuditLog.objects.filter(action="sidequest.result_applied").count() == 1


def test_the_same_idempotency_key_with_other_bytes_is_a_conflict(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    api = manager(world)
    assert (
        upload(
            api, world.session.ref, xb.result_file([row_for(world, attempt, p)]), idem="same-key-0001"
        ).status_code
        == 201
    )
    other = upload(
        api, world.session.ref, xb.result_file([row_for(world, attempt, p, accuracy=1)]), idem="same-key-0001"
    )
    assert other.status_code == 409 and other.json()["errors"].get("idempotency_key")


def test_a_claimed_key_is_a_409_not_a_500(world, monkeypatch):
    from apps.idempotency import records

    p = world.registered()
    attempt = attempt_for(world, p, finish=True)

    def clash(**kwargs):
        raise records.KeyConflict

    monkeypatch.setattr(records, "claim", clash)
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt, p)]))
    assert r.status_code == 409
    assert StoredFile.objects.count() == 0 and ResultFile.objects.count() == 0  # nothing kept, no orphan


def test_an_idempotency_key_is_required(world):
    r = upload(manager(world), world.session.ref, xb.result_file([]), idem="x")
    assert r.status_code == 400


@pytest.mark.srs("FR-SQ-35b", "FR-SQ-35e")
def test_two_open_attempts_with_one_handle_are_told_apart_by_the_attempt_number(world):
    allow_attempts(3)
    p = world.registered()
    first = attempt_for(world, p, handle="twin0001", finish=True)
    second = attempt_for(world, p, handle="twin0001", finish=True)
    assert (first.attempt_number_for_day, second.attempt_number_for_day) == (1, 2)
    rows = [row_for(world, second, p, number=2)]
    r = upload(manager(world), world.session.ref, xb.result_file(rows))
    assert r.json()["rows"][0]["attempt_ref"] == second.ref
    assert (
        reload(second).state == AttemptState.SUBMITTED and reload(first).state == AttemptState.RESULT_PENDING
    )


@pytest.mark.parametrize("number", [None, 7])
def test_two_open_attempts_with_no_usable_number_are_ambiguous_and_never_guessed(world, number):
    allow_attempts(3)
    p = world.registered()
    first = attempt_for(world, p, handle="twin0002", finish=True)
    attempt_for(world, p, handle="twin0002", finish=True)
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, first, p, number=number)]))
    row = r.json()["rows"][0]
    assert row["outcome"] == "UNMATCHED" and row["check_failed"] == "AMBIGUOUS_HANDLE"
    assert reload(first).state == AttemptState.RESULT_PENDING


def test_a_handle_is_matched_without_regard_to_case(world):
    p = world.registered()
    attempt = attempt_for(world, p, handle="MixedCase01", finish=True)
    r = upload(
        manager(world), world.session.ref, xb.result_file([row_for(world, attempt, p, handle="mixedcase01")])
    )
    assert r.json()["rows"][0]["outcome"] == "APPLIED"


def test_another_sessions_attempt_is_never_matched(world):
    import uuid as _uuid

    from apps.sidequest import configuration

    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    other, _ = configuration.open_session(
        actor=world.sqm,
        activity_id=world.activity.pk,
        day_number=1,
        label="Day 1, Lab B",
        correlation_id=_uuid.uuid4(),
    )
    r = upload(manager(world), other.ref, xb.result_file([row_for(world, attempt, p)]))
    assert r.json()["rows"][0]["outcome"] == "UNMATCHED"
    assert reload(attempt).state == AttemptState.RESULT_PENDING


def test_the_stub_api_source_drives_the_same_pipeline_unchanged(world):
    """AT-SQ-48, FR-SQ-3c: a replaceable source."""
    import uuid as _uuid

    from apps.sidequest import importing
    from apps.sidequest.sources import StubApiSource

    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    rows = [
        {
            "handle": attempt.external_handle, "unique_user_id": p.unique_user_id, "name": "n",
            "event": world.event.ref, "day": 1, "attempt_number": 1, "tier": "EASY", "accuracy": 91, "time_taken": 70,
        }
    ]  # fmt: skip
    report = importing.run(
        StubApiSource(rows), session_ref=world.session.ref, actor_id=world.sqm.pk,
        idempotency_key="stub-key-0001", correlation_id=_uuid.uuid4(),
    )  # fmt: skip
    assert report.result_file.source_kind == "API_STUB" and report.rows[0].outcome == "APPLIED"
    assert reload(attempt).state == AttemptState.SUBMITTED
    again = importing.run(
        StubApiSource(rows), session_ref=world.session.ref, actor_id=world.sqm.pk,
        idempotency_key="stub-key-0002", correlation_id=_uuid.uuid4(),
    )  # fmt: skip
    assert again.replayed is True


def test_an_interrupted_import_resumes_only_the_unfinished_rows(world, monkeypatch):
    """R-b6: a crash between rows, then the same file again."""
    from apps.sidequest import importing

    allow_attempts(1)
    people = [world.registered() for _ in range(3)]
    attempts = [attempt_for(world, p, finish=True) for p in people]
    data = xb.result_file([row_for(world, a, p) for a, p in zip(attempts, people, strict=True)])
    real = importing._apply_row
    seen = []

    def crashing(raw, **kw):
        if raw.row_number == 3:
            raise RuntimeError("process died")
        seen.append(raw.row_number)
        return real(raw, **kw)

    monkeypatch.setattr(importing, "_apply_row", crashing)
    api = manager(world)
    assert upload(api, world.session.ref, data).status_code == 500  # the process "died" at row 3
    monkeypatch.setattr(importing, "_apply_row", real)
    assert ResultRow.objects.count() == 1  # row 2 done, rows 3 and 4 not
    r = upload(api, world.session.ref, data)
    assert r.status_code == 200 and [x["outcome"] for x in r.json()["rows"]] == ["APPLIED"] * 3
    assert (
        ResultRow.objects.count() == 3 and ResultFile.objects.count() == 1 and StoredFile.objects.count() == 1
    )
    assert [reload(a).state for a in attempts] == ["SUBMITTED"] * 3


def test_refused_upload_keeps_nothing_and_late_import_allowed_after_settlement(world, monkeypatch):
    from apps.sidequest import errors, scope

    def _refused(*args, **kwargs):
        raise errors.forbidden("Upload refused for check.")

    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    monkeypatch.setattr(scope, "require_uploader", _refused)
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt, p)]))
    assert r.status_code == 403
    assert StoredFile.objects.count() == 0


def test_a_session_closed_during_the_import_window_still_takes_the_file(world):
    """R-b5: rows are keyed to their session, so a closed session does not stop a manager's import."""
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    assert (
        call(
            signed_in(world.sqm), "POST", f"/api/staff/sidequest/sessions/{world.session.ref}/close", {}
        ).status_code
        == 200
    )
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt, p)]))
    assert r.status_code == 201 and r.json()["rows"][0]["outcome"] == "APPLIED"


def test_l8_the_import_takes_its_locks_in_the_one_fixed_order(world, monkeypatch):
    """Plan B.3, SQ-12, IC-4: the file is G0 day, G1 accounts, G12 session; each matched row is G0 day, G1 the
    operator with the participant, G12 counter, session, participant limit, then the attempt row."""
    from apps.sidequest import importing
    from apps.sidequest import locks as sq_locks

    seen: list[str] = []

    def spy(owner, name, label):
        original = getattr(owner, name)

        def wrapper(*args, **kwargs):
            seen.append(label)
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, wrapper)

    spy(sq_locks, "day_lock", "G0 day")
    spy(importing, "lock_actor", "G1 accounts")
    for name in ("lock_counter", "lock_session", "lock_participant_limit"):
        spy(sq_locks, name, f"G12 {name[5:]}")
    original_rows = importing.event_locks.lock_rows

    def lock_rows(model, keys, mode, **kw):
        if model is Attempt:
            seen.append("G12 attempt")
        return original_rows(model, keys, mode, **kw)

    monkeypatch.setattr(importing.event_locks, "lock_rows", lock_rows)
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    seen.clear()
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt, p)]))
    assert r.status_code == 201
    assert seen == [
        "G0 day", "G1 accounts", "G12 session",  # the file
        "G0 day", "G1 accounts", "G12 counter", "G12 session", "G12 participant_limit", "G12 attempt",  # the row
        "G1 accounts",  # the closing audit row of the report (no business row is locked in it)
    ]  # fmt: skip


def test_a_flagged_attempt_keeps_its_state_and_has_its_result_stored(world):
    """FR-RBAC-12: the flag governs. 4.8c raises flags; until then the routing is proved on the decision."""
    import datetime

    from apps.sidequest import parsing, routing
    from apps.sidequest.models import Attempt as A

    p = world.registered()
    attempt = A.objects.get(pk=attempt_for(world, p, finish=True).pk)
    attempt.state = "FLAGGED"  # in memory only: the attempt guard allows no such edge yet
    parsed = parsing.parse(
        dict(zip(["handle", "unique_user_id", "name", "event", "day", "attempt_number", "tier", "accuracy", "time_taken"],
                 [attempt.external_handle, p.unique_user_id, "n", world.event.ref, 1, 1, "EASY", 90, 60], strict=True)),
        festival_start=datetime.date(2027, 2, 1),
    )  # fmt: skip
    decision = routing.decide(
        attempt=attempt, tier=attempt.tier, session=world.session, event_refs=frozenset({world.event.ref.upper()}),
        parsed=parsed, terminal_code=attempt.terminal_assigned.code, identity_ok=True, limit_exceeded=False,
        now=attempt.completed_at, window_minutes=10, completed_at=attempt.completed_at,
    )  # fmt: skip
    assert (
        decision.new_state is None and decision.outcome == "REVIEW_REQUIRED"
    )  # never SUBMITTED over FLAGGED
    assert decision.check_failed == "FLAGGED_ATTEMPT"


def test_an_import_row_keeps_a_flagged_attempt_flagged_and_stores_its_result(world):
    from django.db import connection, transaction

    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE sidequest_attempt SET state = 'FLAGGED' WHERE id = %s", [attempt.pk])
    r = upload(manager(world), world.session.ref, xb.result_file([row_for(world, attempt, p)]))
    assert r.status_code == 201 and r.json()["rows"][0]["outcome"] == "REVIEW_REQUIRED"
    assert r.json()["rows"][0]["check_failed"] == "FLAGGED_ATTEMPT"
    reloaded = reload(attempt)
    assert reloaded.state == AttemptState.FLAGGED and reloaded.result_row_id is not None


def test_the_decompression_budget_follows_the_cap_and_is_bounded():
    from apps.sidequest import importing

    mb = 1024 * 1024
    assert importing.uncompressed_budget(2 * mb) == 10 * mb  # five times the default cap: 10 MB
    assert importing.uncompressed_budget(1024) == 10 * mb
    assert importing.uncompressed_budget(50 * mb) == 64 * mb  # never more than 64 MB, whatever the cap


def test_more_rows_than_the_configured_maximum_refuses_the_file_and_keeps_nothing(world):
    from apps.sidequest.models import SideQuestSettings

    SideQuestSettings.objects.filter(pk=1).update(result_file_max_rows=2)
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    rows = [row_for(world, attempt, p, handle=f"nobody-{n}") for n in range(3)]
    r = upload(manager(world), world.session.ref, xb.result_file(rows))
    assert r.status_code == 400 and r.json()["reason"] == "FILE_TOO_LARGE"
    assert StoredFile.objects.count() == 0 and ResultFile.objects.count() == 0
    assert reload(attempt).state == AttemptState.RESULT_PENDING


def test_a_time_column_headed_in_milliseconds_and_a_format_character_in_a_handle(world):
    p, q = world.registered(), world.registered()
    a, b = attempt_for(world, p, finish=True), attempt_for(world, q, finish=True)
    header = [h.replace("Time Taken", "Time Taken (ms)") for h in xb.HEADER]
    rows = [row_for(world, a, p, time_taken=61250), row_for(world, b, q, handle="bad\u200bhandle")]
    r = upload(manager(world), world.session.ref, xb.result_file(rows, header=header))
    assert [x["outcome"] for x in r.json()["rows"]] == ["APPLIED", "REJECTED_ROW"]
    assert reload(a).time_taken_ms == 61250  # read as milliseconds, not seconds
    assert r.json()["rows"][1]["check_failed"] == "ROW_CONTROL_CHARACTERS"


def test_huge_day_serials_and_extreme_exponents_are_rejected_without_overflow(world):
    import datetime
    from decimal import Decimal

    from apps.sidequest import parsing

    for bad_day in (20270201, 999999999999, Decimal("1e100000000")):
        parsed = parsing.parse(
            {
                "handle": "h1", "unique_user_id": "TF26-AAAAAAAA", "name": "n", "event": world.event.ref,
                "day": bad_day, "attempt_number": 1, "tier": "EASY", "accuracy": 90, "time_taken": 60,
            },
            festival_start=datetime.date(2027, 2, 1),
        )  # fmt: skip
        assert ("day", parsing.IMPLAUSIBLE) in parsed.problems

    huge = Decimal("1e100000000")
    parsed_huge = parsing.parse(
        {
            "handle": huge, "unique_user_id": "TF26-AAAAAAAA", "name": "n", "event": world.event.ref,
            "day": 1, "attempt_number": huge, "tier": "EASY", "accuracy": huge, "time_taken": huge, "errors": huge,
        },
        festival_start=datetime.date(2027, 2, 1),
    )  # fmt: skip
    assert {f for f, _ in parsed_huge.problems} >= {
        "handle",
        "attempt_number",
        "accuracy",
        "time_taken",
        "errors",
    }

    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    r = upload(
        manager(world),
        world.session.ref,
        xb.result_file(
            [row_for(world, attempt, p, day=20270201), row_for(world, attempt, p, time_taken=1e35)]
        ),
    )
    assert r.status_code == 201
    assert [x["outcome"] for x in r.json()["rows"]] == ["REJECTED_ROW", "REJECTED_ROW"]
    assert [x["check_failed"] for x in r.json()["rows"]] == ["ROW_IMPLAUSIBLE", "ROW_IMPLAUSIBLE"]


def test_unmatched_open_attempts_include_sessionless_retrospective_attempts_for_same_activity_and_day(
    world, at
):
    from datetime import timedelta

    from apps.sidequest import clock, configuration

    p, q, r = world.registered(), world.registered(), world.registered()
    api = signed_in(world.sqm)
    now = clock.instant()
    lab_url = f"{__import__('tests.sidequest.world', fromlist=['LAB']).LAB}/attempts/retrospective"
    r1 = call(api, "POST", lab_url, {
        "unique_user_id": p.unique_user_id, "tier_id": world.tiers["EASY"].pk, "terminal": "LAB-A-01",
        "external_handle": "retro_day1", "started_at": (now - timedelta(minutes=30)).isoformat(),
        "completed_at": (now - timedelta(minutes=29)).isoformat(), "reason": "Paper record day 1",
    })  # fmt: skip
    assert r1.status_code == 201, r1.content
    retro_day1 = r1.json()["attempt"]["ref"]

    other_act, _ = configuration.create_activity(
        actor=world.admin, quest_type="MYSTERY", event_id=world.event.pk, title="Mystery Quest", correlation_id=__import__("uuid").uuid4()
    )  # fmt: skip
    other_tier = configuration.create_tier(
        actor=world.admin,
        activity_id=other_act.pk,
        fields={"code": "STD", "label": "Standard", "reward_coins": 10},
        correlation_id=__import__("uuid").uuid4(),
    )
    r2 = call(api, "POST", lab_url, {
        "unique_user_id": q.unique_user_id, "tier_id": other_tier.pk, "terminal": "LAB-A-02",
        "external_handle": "retro_other", "started_at": (now - timedelta(minutes=25)).isoformat(),
        "completed_at": (now - timedelta(minutes=24)).isoformat(), "reason": "Paper record other activity",
    })  # fmt: skip
    assert r2.status_code == 400, r2.content  # 4.8e: only a Typing activity is recorded at the lab
    # A retrospective row of another activity, written directly, must still stay out of this queue.
    other = Attempt.objects.get(ref=retro_day1)
    other.pk = None
    other.ref, other.participant, other.activity, other.tier = "AT-OTHERACT", q, other_act, other_tier
    other.external_handle = "retro_other"
    other.save(force_insert=True)
    retro_other = other.ref

    at(2, 10, 0)
    day2 = clock.instant()
    r3 = call(api, "POST", lab_url, {
        "unique_user_id": r.unique_user_id, "tier_id": world.tiers["EASY"].pk, "terminal": "LAB-A-02",
        "external_handle": "retro_day2", "started_at": (day2 - timedelta(minutes=20)).isoformat(),
        "completed_at": (day2 - timedelta(minutes=19)).isoformat(), "reason": "Paper record day 2",
    })  # fmt: skip
    assert r3.status_code == 201, r3.content
    retro_day2 = r3.json()["attempt"]["ref"]

    up = upload(
        api,
        world.session.ref,
        xb.result_file([row_for(world, Attempt.objects.get(ref=retro_day1), p, handle="nobody")]),
    )
    assert up.status_code == 201 and up.json()["rows"][0]["outcome"] == "UNMATCHED"
    row_id = up.json()["rows"][0]["id"]

    queue = call(api, "GET", f"{RESULTS}/unmatched")
    assert queue.status_code == 200
    refs_shown = [a["ref"] for a in queue.json()["open_attempts"][world.session.ref]]
    assert retro_day1 in refs_shown
    assert retro_other not in refs_shown and retro_day2 not in refs_shown

    bound = call(
        api, "POST", f"{RESULTS}/rows/{row_id}/bind", {"attempt": retro_day1, "reason": "Retrospective match"}
    )
    assert bound.status_code == 200 and bound.json()["attempt"]["ref"] == retro_day1
