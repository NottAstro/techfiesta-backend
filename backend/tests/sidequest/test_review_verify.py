# ruff: noqa: S101, E501
"""4.8c CP-1 tests for `apps.sidequest.verify`: DISQUALIFIED_UNREVERSED, reward entry consistency and
orphan evidence files."""

from __future__ import annotations

import io
import uuid

import pytest
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.files import service as files_service
from apps.files.models import FilePurpose
from apps.ledger import engine, sources
from apps.ledger.engine import Actor
from apps.ledger.types import EntryType
from apps.sidequest import verify
from apps.sidequest.models import (
    Attempt,
    AttemptNote,
    AttemptState,
    FirstCompletion,
    NoteKind,
    ReversalDue,
)
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import attempt_for, row_for, upload
from tests.sidequest.world import signed_in

pytestmark = pytest.mark.django_db


def _rewarded_attempt(world, *, with_first: bool = True):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    row = row_for(world, attempt, p)
    upload(signed_in(world.sqm), world.session.ref, xb.result_file([row]))
    attempt = Attempt.objects.get(pk=attempt.pk)
    cid = uuid.uuid4()

    def credit():
        with transaction.atomic():
            session = engine.lock(
                participants=[p.pk], actor=Actor.staff(world.sqm.pk, roles={Role.SIDEQUEST_MANAGER})
            )
            e1 = session.credit(
                participant=p.pk,
                type=EntryType.QUEST_REWARD,
                amount=10,
                source=sources.Source("quest_attempt", attempt.ref),
                correlation_id=cid,
                reason=attempt.ref,
            )
            e2 = None
            if with_first:
                e2 = session.credit(
                    participant=p.pk,
                    type=EntryType.QUEST_REWARD,
                    amount=25,
                    source=sources.Source("quest_first", str(p.pk)),
                    correlation_id=cid,
                    reason=f"first {attempt.ref}",
                )
            return e1, e2

    e1, e2 = engine.run(credit)
    now = timezone.now()
    Attempt.objects.filter(pk=attempt.pk).update(
        state=AttemptState.REWARDED,
        reviewed_by=world.sqm,
        reviewed_at=now,
        review_decision="APPROVE",
        reward_entry_id=e1.id,
        first_completion_entry_id=e2.id if e2 else None,
        is_first_completion=with_first,
        version=attempt.version + 1,
    )
    FirstCompletion.objects.create(
        participant=p,
        attempt=attempt,
        decided_at=now,
        reward_posted=with_first,
    )
    return p, Attempt.objects.get(pk=attempt.pk)


def test_verify_flags_disqualified_unreversed_until_reversed_or_waived(world):
    p, attempt = _rewarded_attempt(world, with_first=False)
    assert verify.problems() == []

    # Disqualify without reversing yet
    Attempt.objects.filter(pk=attempt.pk).update(state=AttemptState.DISQUALIFIED, version=attempt.version + 1)
    due = ReversalDue.objects.create(
        ref="RD-VERIFY01",
        attempt=attempt,
        entry_id=attempt.reward_entry_id,
        reason="Cheating discovered",
    )
    probs = verify.problems()
    assert len(probs) == 1
    assert attempt.ref in probs[0]
    assert "DISQUALIFIED_UNREVERSED" in probs[0]
    assert due.ref in probs[0]

    # Once reversed, verify is clean
    def reverse():
        with transaction.atomic():
            session = engine.lock(participants=[p.pk], actor=Actor.staff(world.admin.pk, roles={Role.ADMIN}))
            return session.reverse(
                entry_id=attempt.reward_entry_id,
                correlation_id=uuid.uuid4(),
                reason="Disqualification reversal",
            )

    engine.run(reverse)
    assert verify.problems() == []


def test_verify_flags_orphan_evidence_file_until_referenced(world, private_media):
    p, attempt = _rewarded_attempt(world, with_first=False)
    sf = files_service.store(
        FilePurpose.SQ_EVIDENCE,
        io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 32),
        detected_type="png",
        owner=world.volunteer,
    )
    assert any(sf.ref in prob and "orphan SQ_EVIDENCE" in prob for prob in verify.problems())
    AttemptNote.objects.create(
        attempt=attempt,
        author=world.volunteer,
        kind=NoteKind.EVIDENCE,
        text="Attached screenshot",
        stored_file=sf,
    )
    assert verify.problems() == []
