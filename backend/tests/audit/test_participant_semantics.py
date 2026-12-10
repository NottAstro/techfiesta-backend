"""N-9: the audit `participant` column holds PARTICIPANT subjects only; staff subjects are on the typed target
and, for grants, in `metadata["holder_account_id"]`."""

from __future__ import annotations

import uuid

import pytest

from apps.access import services as access_services
from apps.accounts.models import Role
from apps.accounts.passwords import participant_of
from apps.audit import service
from apps.audit.actions import AuditAction
from tests.access.helpers import do_grant, do_revoke, grant_audits, lapsed_grant, signed_in, staff
from tests.accounts.auth_api import account

pytestmark = pytest.mark.django_db


def test_grant_revoke_and_expiry_audits_of_a_staff_holder_have_no_participant():
    admin, holder = staff(Role.ADMIN), staff(Role.EVENT_COORDINATOR)
    api = signed_in(admin)
    grant_id = do_grant(api, holder, "SIDEQUEST_REVIEW").json()["grant"]["id"]
    do_revoke(api, grant_id, reason="Not needed")
    lapsed = lapsed_grant(holder, admin)
    assert access_services.record_expired_grants() == 1

    rows = [
        grant_audits(grant_id, AuditAction.PERMISSION_GRANTED).get(),
        grant_audits(grant_id, AuditAction.PERMISSION_REVOKED).get(),
        grant_audits(lapsed.pk, AuditAction.PERMISSION_EXPIRED).get(),
    ]
    for row in rows:
        assert row.participant_id is None
        assert row.metadata["holder_account_id"] == holder.pk
        assert row.target_type == "permission_grant"


def test_an_audit_about_a_participant_subject_keeps_the_participant():
    person = account()
    assert person.role == Role.PARTICIPANT and participant_of(person) == person
    admin = staff(Role.ADMIN)
    assert participant_of(admin) is None
    row = service.record(
        AuditAction.ACCOUNT_SUSPENDED,
        actor=admin,
        participant=participant_of(person),
        reason="Misuse",
        correlation_id=uuid.uuid4(),
    )
    assert row.participant_id == person.pk


def test_a_correction_copies_a_participant_subject_but_not_a_staff_subject():
    admin, holder, person = staff(Role.ADMIN), staff(Role.EVENT_COORDINATOR), account()
    staff_row = service.record(
        AuditAction.ACCOUNT_SUSPENDED,
        actor=admin,
        participant=None,
        target=("account", str(holder.pk)),
        reason="Misuse",
        correlation_id=uuid.uuid4(),
    )
    participant_row = service.record(
        AuditAction.ACCOUNT_SUSPENDED,
        actor=admin,
        participant=person,
        reason="Misuse",
        correlation_id=uuid.uuid4(),
    )
    for original, expected in ((staff_row, None), (participant_row, person.pk)):
        correction = service.record_correction(
            original.audit_id,
            actor=admin,
            reason="Fix",
            correction={"note": "x"},
            correlation_id=uuid.uuid4(),
        )
        assert correction.participant_id == expected
