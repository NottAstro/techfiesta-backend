# ruff: noqa: E501
"""4.14c, owner decision 13 of 17 December 2026: a SideQuest coin reversal that was filed and then rejected
blocks close-out until an Admin waives it with a reason. The waiver is audited and listed in the close-out
report; without it the blocker stays."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, transaction

from apps.accounts.models import Account, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.ledger import corrections
from apps.reconciliation import checks, closeout
from apps.reconciliation.types import CheckStatus
from apps.sidequest import reversal_due, verify
from apps.sidequest.models import ReversalDue, ReversalRejectionWaiver
from tests.festival.fest_helpers import make_account
from tests.sidequest.test_closeout_flags import approve, flag, resolve
from tests.sidequest.test_review_flags_and_evidence import LAB, _submitted
from tests.sidequest.world import call, signed_in

pytestmark = pytest.mark.django_db
PASS, FAIL = CheckStatus.PASS, CheckStatus.FAIL
REASON = "The participant has already spent the coins"


def cid() -> uuid.UUID:
    return uuid.uuid4()


def sidequest_integrity() -> str:
    """I-1's verdict on the SideQuest module (this world's hand-made orders fail the registrations module)."""
    return checks.evaluate("I-1").detail["sidequest"]


def due_of(world) -> ReversalDue:
    world.proctor(world.volunteer, session=True)
    _, attempt = _submitted(world)
    approve(world, attempt)
    resolve(world, flag(world, attempt), "DISQUALIFY")
    [due] = ReversalDue.objects.filter(attempt=attempt)
    return due


def filed(world) -> tuple:
    """Filed by a Coin Manager, so it waits for an Admin."""
    due = due_of(world)
    manager = make_account(Role.COIN_MANAGER)
    done = reversal_due.file_reversal(
        actor_id=manager.pk, due_ref=due.ref, reason="Disqualified", correlation_id=cid()
    )
    return due, manager, done.request_ref


def reject(world, request_ref: str) -> None:
    corrections.reject(
        actor_id=world.admin.pk,
        table=corrections.Kind.REVERSAL,
        ref=request_ref,
        reason="Not agreed",
        correlation_id=cid(),
    )


def waive(actor, due, reason: str = REASON):
    return reversal_due.waive_reversal(
        actor_id=actor.pk, due_ref=due.ref, reason=reason, correlation_id=cid()
    )


def refused(actor, due, status: int = 409, **over) -> ApiError:
    with pytest.raises(ApiError) as caught:
        waive(actor, due, **over)
    assert caught.value.status == status, caught.value.message
    return caught.value


@pytest.mark.srs("FR-ANL-20", "FR-SQ-46", scope="infrastructure")
def test_a_rejected_reversal_blocks_until_an_admin_waives_it_with_a_reason(world, private_media):
    due, _, request_ref = filed(world)
    refused(world.admin, due)  # still waiting for approval: nothing to waive
    reject(world, request_ref)
    result = checks.evaluate("I-1")
    assert result.status == FAIL and result.detail["sidequest"] == "FAIL"
    listed = call(signed_in(world.admin), "GET", f"{LAB}/reversals-due").json()["results"]
    assert [(row["ref"], row["status"]) for row in listed] == [(due.ref, "REJECTED")]
    assert closeout.build_report()["reversal_waivers"] == []

    refused(world.admin, due, 400, reason="  ")
    done = call(signed_in(world.admin), "POST", f"{LAB}/reversals-due/{due.ref}/waive", {"reason": REASON})
    assert done.status_code == 200, done.content
    assert done.json()["reversal_due"]["status"] == "WAIVED"
    assert done.json()["reversal_due"]["waive_reason"] == REASON

    assert verify.problems(hash_files=False) == [] and sidequest_integrity() == "PASS"
    assert checks.evaluate("L-4").status == PASS
    audit = AuditLog.objects.get(action=AuditAction.SIDEQUEST_REVERSAL_DUE_WAIVED)
    assert audit.reason == REASON and audit.metadata["reversal_request_ref"] == request_ref
    [row] = closeout.build_report()["reversal_waivers"]
    assert (row["reversal_due"], row["reversal_request_ref"]) == (due.ref, request_ref)
    assert (
        row["transaction_id"] == due.entry.ref and row["coins"] == due.entry.abs_effect and row["waived_at"]
    )
    assert call(signed_in(world.admin), "GET", f"{LAB}/reversals-due").json()["results"] == []
    refused(world.admin, due)  # once only
    assert ReversalRejectionWaiver.objects.count() == 1


def test_only_an_admin_waives_and_never_their_own_request(world, private_media):
    due, manager, request_ref = filed(world)
    reject(world, request_ref)
    for role in (Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER):
        actor = make_account(role)
        refused(actor, due, 403)
        response = call(signed_in(actor), "POST", f"{LAB}/reversals-due/{due.ref}/waive", {"reason": REASON})
        assert response.status_code == 403, role
    Account.objects.filter(pk=manager.pk).update(role=Role.ADMIN)  # promoted after filing
    assert "your own" in refused(manager, due, 403).message
    assert ReversalRejectionWaiver.objects.count() == 0 and sidequest_integrity() == "FAIL"


def test_a_stale_waiver_is_refused(world, private_media):
    due, _, request_ref = filed(world)
    reject(world, request_ref)
    # someone files the same transaction again, directly: that request decides it now
    again = corrections.request_reversal(
        actor_id=make_account(Role.COIN_MANAGER).pk,
        transaction_id=due.entry.ref,
        reason="Second try",
        request_key="second-try-1",
        correlation_id=cid(),
    )
    refused(world.admin, due)
    corrections.approve(
        actor_id=world.admin.pk,
        table=corrections.Kind.REVERSAL,
        ref=again.request.ref,
        note="Agreed",
        correlation_id=cid(),
    )
    refused(world.admin, due)  # already reversed: nothing is owed
    assert ReversalRejectionWaiver.objects.count() == 0 and sidequest_integrity() == "PASS"


def test_the_database_accepts_only_a_rejected_request_and_never_changes_a_waiver(world, private_media):
    due, _, request_ref = filed(world)

    def insert():
        with transaction.atomic():
            ReversalRejectionWaiver.objects.create(
                due=due,
                request_ref=request_ref,
                waived_by=world.admin,
                waived_at=due.raised_at,
                reason=REASON,
            )

    with pytest.raises(DatabaseError, match="rejected"):
        insert()
    reject(world, request_ref)
    insert()
    for change in (lambda rows: rows.update(reason="Changed"), lambda rows: rows.delete()):
        with pytest.raises(DatabaseError), transaction.atomic():
            change(ReversalRejectionWaiver.objects.all())
