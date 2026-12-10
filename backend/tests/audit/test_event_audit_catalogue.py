# ruff: noqa: S101  (test assertions)
"""The five audit codes of slice 4.3 and the reason rule (plan §8, §12.1; E-20, SD-106 (6))."""

from __future__ import annotations

import re
import uuid

import pytest

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit import service
from apps.audit.actions import REASON_REQUIRED, AuditAction

pytestmark = pytest.mark.django_db

NEW_CODES = {
    "EXHIBIT_CHANGED": "config.exhibit_changed",
    "EVENT_CHANGED": "config.event_changed",
    "EVENT_STATE_CHANGED": "config.event_state_changed",
    "EVENT_ASSIGNED": "access.event_assigned",
    "EVENT_UNASSIGNED": "access.event_unassigned",
}


def _admin() -> Account:
    return Account.objects.create_account(
        f"audit-cat-{uuid.uuid4().hex[:8]}@example.com",
        password="correct horse battery staple",
        full_name="Catalogue Tester",
        role=Role.ADMIN,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


def test_the_five_codes_exist_with_their_catalogue_values():
    # Deliberate change (4.3 plan §12.1, E-20): five codes join the catalogue.
    assert {name: AuditAction[name].value for name in NEW_CODES} == NEW_CODES
    assert all(re.fullmatch(r"[a-z_]+\.[a-z_]+", code) for code in NEW_CODES.values())


def test_only_the_state_change_joins_the_codes_that_require_a_reason():
    """SD-106 (6): every transition needs a reason; the conditional reasons of E-21 are the service's.
    Mutation caught: add `config.event_changed` to the static set (a routine edit would need a reason)."""
    assert AuditAction.EVENT_STATE_CHANGED in REASON_REQUIRED
    for name in ("EXHIBIT_CHANGED", "EVENT_CHANGED", "EVENT_ASSIGNED", "EVENT_UNASSIGNED"):
        assert AuditAction[name] not in REASON_REQUIRED, name


def test_a_state_change_record_without_a_reason_is_refused_and_with_one_carries_the_event_ref():
    admin = _admin()
    with pytest.raises(service.AuditError):
        service.record(
            AuditAction.EVENT_STATE_CHANGED, actor=admin, correlation_id=uuid.uuid4(), event_ref="EV-ABCDEFGH"
        )
    entry = service.record(
        AuditAction.EVENT_STATE_CHANGED,
        actor=admin,
        correlation_id=uuid.uuid4(),
        event_ref="EV-ABCDEFGH",
        target=("event", "7"),
        reason="Opening registration",
        previous_status="PUBLISHED",
        new_status="REGISTRATION_OPEN",
    )
    assert (entry.module, entry.event_ref, entry.new_status) == ("config", "EV-ABCDEFGH", "REGISTRATION_OPEN")


def test_an_assignment_record_names_no_participant_and_its_module_is_access():
    admin = _admin()
    entry = service.record(
        AuditAction.EVENT_ASSIGNED,
        actor=admin,
        correlation_id=uuid.uuid4(),
        event_ref="EV-ABCDEFGH",
        target=("event_staff_assignment", "3"),
        metadata={"account_id": 5, "kind": "VOLUNTEER"},
    )
    assert (entry.module, entry.participant_id) == ("access", None)
