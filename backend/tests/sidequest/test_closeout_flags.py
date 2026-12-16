# ruff: noqa: E501
"""4.14b2 over SideQuest: check S-1 (flags), the unfiled reversals in L-4, and the `attempts` export."""

from __future__ import annotations

import uuid

import pytest
from django.utils import timezone

from apps.accounts.models import Account
from apps.reconciliation import checks
from apps.reconciliation.types import CheckStatus
from apps.sidequest import reversal_due
from apps.sidequest.models import Attempt, ProctorFlag, ReversalDue
from tests.reconciliation.test_exports import parse
from tests.sidequest.test_review_flags_and_evidence import LAB, _submitted
from tests.sidequest.world import call, signed_in

pytestmark = pytest.mark.django_db
PASS, FAIL = CheckStatus.PASS, CheckStatus.FAIL


def approve(world, attempt):
    body = {"decision": "APPROVE", "version": attempt.version}
    assert call(signed_in(world.sqm), "POST", f"{LAB}/attempts/{attempt.ref}/review", body).status_code == 200


def flag(world, attempt) -> str:
    body = {"observation": "PHONE", "reason": "Phone visible"}
    response = call(signed_in(world.volunteer), "POST", f"{LAB}/attempts/{attempt.ref}/flag", body)
    assert response.status_code == 201, response.content
    return response.json()["flag"]["ref"]


def resolve(world, ref: str, resolution: str):
    body = {"resolution": resolution, "reason": "Video checked"}
    assert call(signed_in(world.sqm), "POST", f"{LAB}/flags/{ref}/resolve", body).status_code == 200


@pytest.mark.srs("FR-ANL-20", "FR-SQ-46", scope="infrastructure")
def test_s1_an_unresolved_flag_on_a_decided_or_undecided_attempt_blocks(world, private_media):
    assert checks.evaluate("S-1").status == PASS
    world.proctor(world.volunteer, session=True)
    _, decided = _submitted(world)
    approve(world, decided)
    after_reward = flag(world, decided)
    result = checks.evaluate("S-1")
    assert result.status == FAIL and result.refs == [after_reward] and result.counts == {"open_flags": 1}
    assert result.acknowledgeable is False
    resolve(world, after_reward, "DISMISS")
    assert checks.evaluate("S-1").status == PASS
    _, undecided = _submitted(world)
    open_flag = flag(world, undecided)
    assert checks.evaluate("S-1").refs == [open_flag]
    undecided.refresh_from_db()
    body = {"decision": "REJECT", "version": undecided.version, "notes": "Confirmed"}
    assert (
        call(signed_in(world.sqm), "POST", f"{LAB}/attempts/{undecided.ref}/review", body).status_code == 200
    )
    assert checks.evaluate("S-1").status == PASS


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_l4_counts_a_sidequest_reversal_that_is_neither_filed_nor_waived(world, private_media):
    world.proctor(world.volunteer, session=True)
    _, attempt = _submitted(world)
    approve(world, attempt)
    resolve(world, flag(world, attempt), "DISQUALIFY")
    [due] = ReversalDue.objects.filter(attempt=attempt)
    result = checks.evaluate("L-4")
    assert result.status == FAIL and result.refs == [due.ref]
    assert result.counts == {"pending": 0, "unfiled_reversals": 1}
    reversal_due.waive_reversal(
        actor_id=world.admin.pk,
        due_ref=due.ref,
        reason="Already settled by hand",
        correlation_id=uuid.uuid4(),
    )
    assert checks.evaluate("L-4").status == PASS


def test_l4_a_filed_and_applied_reversal_no_longer_counts(world, private_media):
    world.proctor(world.volunteer, session=True)
    _, attempt = _submitted(world)
    approve(world, attempt)
    resolve(world, flag(world, attempt), "DISQUALIFY")
    [due] = ReversalDue.objects.filter(attempt=attempt)
    reversal_due.file_reversal(
        actor_id=world.admin.pk, due_ref=due.ref, reason="Disqualified", correlation_id=uuid.uuid4()
    )
    assert checks.evaluate("L-4").status == PASS


@pytest.mark.srs("FR-ANL-21", "NFR-PRIV-1", scope="infrastructure")
def test_the_attempts_export_has_its_columns_and_no_answer_handle_note_or_evidence(world, private_media):
    world.proctor(world.volunteer, session=True)
    participant, attempt = _submitted(world)
    Account.objects.filter(pk=participant.pk).update(full_name="Very Secret Name", mobile="9876543210")
    flag(world, attempt)
    client = signed_in(world.admin).client
    today = timezone.localdate().isoformat()
    url = f"/api/admin/exports/attempts?from={today}&to={today}"
    response = client.get(url)
    assert response.status_code == 200 and response["Cache-Control"] == "no-store", response.content
    header, row = parse(response)
    assert header == [
        "Attempt ref",
        "Participant Unique User ID",
        "Activity",
        "Tier",
        "State",
        "Reviewer Unique User ID",
        "Flags",
        "Created at",
    ]
    assert row[:5] == [attempt.ref, participant.unique_user_id, "Typing Quest", "EASY", "FLAGGED"]
    assert row[6] == "1"
    handle = Attempt.objects.get(pk=attempt.pk).external_handle
    for secret in ("Very Secret Name", "9876543210", handle, "Phone visible", ProctorFlag.objects.get().ref):
        assert secret.encode() not in response.content
    assert len(parse(client.get(f"{url}&activity={world.activity.pk}"))) == 2
    assert len(parse(client.get(f"{url}&activity={world.activity.pk + 1000}"))) == 1
    for bad in ("", "?from=2026-01-01&to=2026-03-01", f"?from={today}&to={today}&activity=x"):
        assert client.get(f"/api/admin/exports/attempts{bad}").status_code == 400, bad
