# ruff: noqa: E501
"""4.14c: what waited for slice 4.9 — check I-1 over the challenge records (FR-ANL-20), the Challenges
dashboard group (FR-ANL-2) and the challenge assignments export (FR-ANL-21, 22). Synthetic data only; the fee
and reward values are fixtures."""

from __future__ import annotations

import csv
import io

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.challenges import verification, verify
from apps.challenges.models import AssignmentState as S
from apps.challenges.models import ChallengeAssignment, ChallengeEvidence
from apps.files.models import FilePurpose, StoredFile
from apps.ledger import releasers, sources
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.reconciliation import checks
from apps.reconciliation.types import VERIFY_MODULES, VERIFY_OPTIONS, CheckStatus
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, cid, definition, reload
from tests.festival.fest_helpers import make_account
from tests.ledger.helpers import credit, posting
from tests.reconciliation.helpers import BASE as RECONCILIATION
from tests.reconciliation.helpers import REASON, admin, post, signed_in
from tests.sidequest.world import ist

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
DASHBOARD = "/api/admin/analytics/dashboard/challenges"
EXPORT = "/api/admin/exports/challenges"


@pytest.fixture(autouse=True)
def at(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))


@pytest.fixture(autouse=True)
def probe_source():
    sources.register("probe", "A test-only business event")  # what the `credit` helper posts under
    releasers.register("probe", releasers.default_releaser)
    yield
    releasers.unregister("probe")


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


@pytest.fixture
def world(db):
    return ChallengeWorld()


def assigned(world, *, coins: int = 0) -> tuple:
    who, row = world.assigned()
    if coins:
        credit(who, coins)
    return who, row


def accepted(world, *, coins: int = 0) -> tuple:
    who, row = assigned(world, coins=coins)
    world.act(who, row, "accept")
    return who, reload(row)


def complete(world, row) -> ChallengeAssignment:
    verification.verify(
        actor=world.sqm, ref=row.ref, decision="COMPLETE", reason="Seen at the stall", correlation_id=cid()
    )
    return reload(row)


def paid_pool(world, **over):
    world.pool(definition(is_free=False, acceptance_fee=3, completion_offset_minutes=2880, **over))


def stray_entry(who, entry_type: EntryType, amount: int, assignment_pk: int) -> str:
    """A ledger entry under the challenge source that no assignment records."""
    source = Source("challenge_assignment", str(assignment_pk))
    with posting([who]) as session:
        post_it = session.debit if entry_type == EntryType.CHALLENGE_ACCEPT_FEE else session.credit
        entry = post_it(
            participant=who.pk, type=entry_type, amount=amount, source=source, correlation_id=cid()
        )
    return entry.ref


# --- the integrity check ------------------------------------------------------------------------------------


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_i1_includes_the_challenge_records_and_reads_the_database_only():
    assert "apps.challenges.verify" in VERIFY_MODULES and len(VERIFY_MODULES) == 11
    assert VERIFY_OPTIONS["apps.challenges.verify"] == {"hash_files": False}
    result = checks.evaluate("I-1")
    assert result.status == CheckStatus.PASS and result.detail["challenges"] == "PASS"


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_a_sound_fee_and_reward_history_passes(world):
    paid_pool(world)
    _, row = accepted(world, coins=10)
    complete(world, row)
    accepted(world, coins=10)
    assert verify.problems() == []


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
@pytest.mark.parametrize("entry_type", [EntryType.CHALLENGE_REWARD, EntryType.CHALLENGE_ACCEPT_FEE])
def test_a_failing_challenge_record_blocks_the_close_and_cannot_be_acknowledged(world, entry_type):
    paid_pool(world)
    who, row = assigned(world, coins=10)
    ref = stray_entry(who, entry_type, 3, row.pk)
    assert len(verify.problems()) == 1 and ref in verify.problems()[0]
    result = checks.evaluate("I-1")
    assert (result.status, result.detail["challenges"]) == (CheckStatus.FAIL, "FAIL")
    assert result.acknowledgeable is False and any(line.startswith("challenges: ") for line in result.refs)
    client = signed_in(admin())
    preview = post(client, f"{RECONCILIATION}/closeout/preview").json()
    refused = post(
        client,
        f"{RECONCILIATION}/closeout/close",
        {"reason": REASON, "confirm": "CLOSE RECONCILIATION", "report_sha256": preview["report_sha256"]},
    )
    assert refused.status_code == 409 and refused.json()["detail_code"] == "CHECKS_FAILED"


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_a_challenge_check_that_raises_fails_closed(monkeypatch):
    monkeypatch.setattr(verify, "problems", lambda **options: 1 / 0)
    result = checks.evaluate("I-1")
    assert (result.status, result.detail["challenges"]) == (CheckStatus.FAIL, "FAIL")
    assert "challenges: could not be run" in result.refs


def test_a_reward_or_fee_of_the_wrong_size_is_reported(world):
    paid_pool(world)
    who, row = accepted(world, coins=10)
    # the reward link trigger checks the type, owner and source, not the amount
    entry = stray_entry(who, EntryType.CHALLENGE_REWARD, 999, row.pk)
    from apps.ledger.models import LedgerEntry

    ChallengeAssignment.objects.filter(pk=row.pk).update(state=S.COMPLETED, completed_at=clock.instant())
    ChallengeAssignment.objects.filter(pk=row.pk).update(
        state=S.REWARDED, reward_entry_id=LedgerEntry.objects.get(ref=entry).pk
    )
    assert verify.problems() == [f"reward entry {entry} differs from the terms of {row.ref}"]


def test_evidence_records_must_agree_both_ways_and_bytes_are_optional(world):
    world.pool()
    _, without_files = accepted(world)
    _, without_ref = accepted(world)
    ChallengeAssignment.objects.filter(pk=without_files.pk).update(
        evidence_ref="CE-AAAAAAAA", evidence_submitted_at=clock.instant()
    )
    stored = StoredFile.objects.create(
        ref="SF-AAAAAAAA",
        purpose=FilePurpose.CHALLENGE_EVIDENCE,
        storage_name="missing/nothing.png",
        detected_type="png",
        owner_account=Account.objects.get(pk=without_ref.participant_id),
        size_bytes=1,
        sha256="0" * 64,
    )
    ChallengeEvidence.objects.create(assignment=without_ref, stored_file=stored, position=1)
    records = [
        f"assignment {without_files.ref} records evidence that has no file",
        f"assignment {without_ref.ref} has evidence files but records no submission",
    ]
    assert verify.problems(hash_files=False) == records
    assert verify.problems() == [
        *records,
        f"evidence SF-AAAAAAAA of {without_ref.ref} is missing or changed",
    ]


# --- the dashboard group ------------------------------------------------------------------------------------


def figures() -> dict:
    response = signed_in(admin()).get(DASHBOARD)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["group"] == "challenges" and body["computed_at"]
    return {f["key"]: f for f in body["figures"]}


def one_of_each(world):
    """Six assignments: waiting, accepted, rewarded, failed, rejected, expired. Three fees of 3 coins."""
    paid_pool(world)
    assigned(world)
    accepted(world, coins=10)
    _, rewarded = accepted(world, coins=10)
    complete(world, rewarded)
    _, failed = accepted(world, coins=10)
    verification.verify(
        actor=world.sqm, ref=failed.ref, decision="FAIL", reason="Not done", correlation_id=cid()
    )
    who, rejected = assigned(world)
    world.act(who, rejected, "reject")
    _, expired = assigned(world)
    ChallengeAssignment.objects.filter(pk=expired.pk).update(state=S.EXPIRED, closed_at=clock.instant())
    return rewarded


@pytest.mark.srs("FR-ANL-2", "FR-ANL-4")
def test_the_challenges_group_counts_every_metric_of_the_srs_row(world):
    one_of_each(world)
    found = {key: f["value"] for key, f in figures().items()}
    assert found == {
        "challenges.assigned": 6,
        "challenges.accepted": 3,
        "challenges.rejected": 1,
        "challenges.expired": 1,
        "challenges.completed": 1,
        "challenges.failed": 1,
        "challenges.completion_rate": 33.3,
        "challenges.fee_coins": 9,
    }


@pytest.mark.srs("FR-ANL-3", scope="infrastructure")
def test_every_challenges_figure_drills_to_records_that_reconcile(world):
    one_of_each(world)
    client = signed_in(admin())
    for key, shown in figures().items():
        route, params = shown["drill"]["route"], shown["drill"]["params"]
        assert route.startswith("/reports/records/"), key
        path = "/api/admin/analytics/records/" + route.removeprefix("/reports/records/")
        done = client.get(path, params)
        assert done.status_code == 200, (key, done.content)
        body = done.json()
        if shown["unit"] == "percent":
            found = round(100 * body["matched"] / body["count"], 1)
        else:
            found = body[{"count": "count", "coins": "total"}[shown["unit"]]]
        assert found == shown["value"], key


@pytest.mark.srs("FR-ANL-2")
def test_an_empty_group_has_zero_counts_and_no_rate():
    found = figures()
    assert found["challenges.assigned"]["value"] == 0 and found["challenges.fee_coins"]["value"] == 0
    assert found["challenges.completion_rate"]["value"] is None
    assert found["challenges.rejected"]["drill"] == {
        "route": "/reports/records/challenge-assignments",
        "params": {"state": "REJECTED"},
    }


@pytest.mark.srs("NFR-ANL-1")
def test_the_challenges_group_runs_a_fixed_number_of_statements(world):
    client = signed_in(admin())

    def count() -> int:
        with CaptureQueriesContext(connection) as ctx:
            assert client.get(DASHBOARD).status_code == 200
        return len(ctx.captured_queries)

    empty = count()
    one_of_each(world)
    assert count() == empty


# --- the export ---------------------------------------------------------------------------------------------


def rows_of(response) -> list[list[str]]:
    assert response.status_code == 200, response.content
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


def window(row) -> str:
    from django.utils import timezone

    day = timezone.localtime(row.assigned_at).date().isoformat()
    return f"from={day}&to={day}"


@pytest.mark.srs("FR-ANL-21", "FR-ANL-22", "NFR-PRIV-1", scope="infrastructure")
def test_the_challenge_assignments_export_has_the_minimum_columns_and_is_audited(world):
    rewarded = one_of_each(world)
    response = signed_in(admin()).get(f"{EXPORT}?{window(rewarded)}")
    rows = rows_of(response)
    assert rows[0] == [
        "Assignment ref",
        "Participant Unique User ID",
        "Challenge ref",
        "Challenge",
        "Festival day",
        "State",
        "Fee charged (coins)",
        "Reward paid (coins)",
        "Assigned at",
        "Accepted at",
        "Completed at",
        "Closed at",
    ]
    assert len(rows) == 7 and response["Cache-Control"] == "no-store"
    found = {row[0]: row for row in rows[1:]}
    who = Account.objects.get(pk=rewarded.participant_id)
    line = found[rewarded.ref]
    assert line[1] == who.unique_user_id and line[2] == rewarded.terms_snapshot["ref"]
    assert line[5:8] == ["REWARDED", "3", "8"] and line[8] and line[9] and line[10] and not line[11]
    text = response.content.decode("utf-8-sig")
    assert who.email not in text and who.full_name not in text and "Seen at the stall" not in text
    audit = AuditLog.objects.get(action="reconciliation.exported")
    assert audit.metadata["kind"] == "challenges" and audit.metadata["row_count"] == 6


@pytest.mark.srs("FR-ANL-21", "AT-ANL-08", scope="infrastructure")
def test_a_challenge_name_cannot_become_a_formula(world):
    world.pool(definition(name="=HYPERLINK(1)"))
    _, row = assigned(world)
    rows = rows_of(signed_in(admin()).get(f"{EXPORT}?{window(row)}"))
    assert rows[1][3] == "'=HYPERLINK(1)" and rows[1][6] == rows[1][7] == ""


@pytest.mark.srs("FR-ANL-21", scope="infrastructure")
def test_the_challenge_export_needs_a_window_and_an_admin():
    client = signed_in(admin())
    assert client.get(EXPORT).status_code == 400
    assert client.get(f"{EXPORT}?from=2027-01-01&to=2027-03-01").status_code == 400
    assert client.get(f"{EXPORT}?from=2027-01-01&to=2027-01-02&state=REWARDED").status_code == 400
    for role in (Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER, Role.EVENT_COORDINATOR):
        response = signed_in(make_account(role)).get(f"{EXPORT}?from=2027-01-01&to=2027-01-02")
        assert response.status_code == 403, role
