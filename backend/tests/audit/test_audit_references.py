"""Audit references keep their target: an account that appears in the audit log cannot be deleted
(FR-AUD-3, FR-DATA-24; OD-29 "delete means suspend"), and actor columns stay consistent."""

from __future__ import annotations

import itertools
import uuid

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit import service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog

pytestmark = pytest.mark.django_db

FOREIGN_KEY_VIOLATION = "23503"

_uid_numbers = itertools.count(1)


def _account(email: str, role: str = Role.PARTICIPANT) -> Account:
    participant_type = ParticipantType.NMIMS if role == Role.PARTICIPANT else ParticipantType.STAFF
    # SD-18: an ACTIVE participant carries a valid Unique User ID (FR-TEAM-17; enforced since Task 2).
    uid = f"TF26-{next(_uid_numbers):08d}" if role == Role.PARTICIPANT else None
    return Account.objects.create_account(
        email,
        full_name="Test Person",
        role=role,
        participant_type=participant_type,
        state=AccountState.ACTIVE,
        unique_user_id=uid,
    )


@pytest.mark.srs("FR-DATA-24", scope="infrastructure")
@pytest.mark.parametrize("reference", ["actor", "participant"])
def test_the_orm_refuses_to_delete_an_account_the_audit_log_references(reference):
    admin = _account("admin@example.com", role=Role.ADMIN)
    subject = _account("subject@example.com")
    if reference == "actor":
        service.record(AuditAction.LOGIN, actor=subject, correlation_id=uuid.uuid4())
    else:
        service.record(
            AuditAction.ACCOUNT_SUSPENDED,
            actor=admin,
            participant=subject,
            reason="r",
            correlation_id=uuid.uuid4(),
        )
    with pytest.raises(ProtectedError):
        subject.delete()
    assert Account.objects.filter(pk=subject.pk).exists()


@pytest.mark.srs("FR-DATA-24", scope="infrastructure")
def test_the_database_itself_refuses_the_delete_when_the_orm_is_bypassed():
    subject = _account("subject@example.com")
    service.record(AuditAction.LOGIN, actor=subject, correlation_id=uuid.uuid4())
    with pytest.raises(IntegrityError) as refused, transaction.atomic(), connection.cursor() as cursor:
        # Django's foreign keys are DEFERRABLE INITIALLY DEFERRED; force the check now instead of at commit.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("DELETE FROM accounts_account WHERE id = %s", [subject.pk])
    assert refused.value.__cause__.sqlstate == FOREIGN_KEY_VIOLATION
    assert Account.objects.filter(pk=subject.pk).exists()


def test_an_account_absent_from_the_audit_log_can_still_be_deleted():
    unreferenced = _account("unused@example.com")
    unreferenced.delete()
    assert not Account.objects.filter(email="unused@example.com").exists()


def test_a_system_or_anonymous_record_cannot_carry_an_account():
    someone = _account("someone@example.com")
    for role in ("SYSTEM", "ANONYMOUS"):
        with pytest.raises(IntegrityError), transaction.atomic():
            AuditLog.objects.create(
                action="identity.login", actor=someone, actor_role=role, correlation_id=uuid.uuid4()
            )
