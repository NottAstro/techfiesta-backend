"""Recording audit events (SRS §3.4): the FR-AUD-2 fields, transaction participation, credential exclusion,
and corrections by compensating entries (TB-49 condition; §2.2.1)."""

from __future__ import annotations

import itertools
import uuid

import pytest
from django.db import IntegrityError, transaction
from django.test import RequestFactory

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit import service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.audit.service import ANONYMOUS, SYSTEM, AuditError

pytestmark = pytest.mark.django_db

_uid_numbers = itertools.count(1)


def _account(
    email: str, role: str = Role.PARTICIPANT, participant_type: str = ParticipantType.NMIMS
) -> Account:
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


@pytest.fixture
def admin() -> Account:
    return _account("admin@example.com", role=Role.ADMIN, participant_type=ParticipantType.STAFF)


@pytest.fixture
def participant() -> Account:
    return _account("participant@example.com")


# --- FR-AUD-2: every field ---------------------------------------------------------------------------------


@pytest.mark.srs("FR-AUD-2")
def test_AT_AUD_02_a_record_carries_every_field_the_srs_requires(admin, participant):
    correlation = service.new_correlation_id()
    created = service.record(
        AuditAction.ACCOUNT_SUSPENDED,
        actor=admin,
        correlation_id=correlation,
        participant=participant,
        target=("account", str(participant.pk)),
        event_ref="evt_7f2a",
        terminal_ref="LAB-07",
        reason="Repeated misconduct at the lab",
        previous_status="ACTIVE",
        new_status="SUSPENDED",
        source_address="203.0.113.7",
        metadata={"case_number": 3},
    )
    entry = AuditLog.objects.get(pk=created.pk)

    assert isinstance(entry.audit_id, uuid.UUID)  # Audit ID
    assert entry.actor == admin  # Actor ID
    assert entry.actor_role == Role.ADMIN  # Actor type: role at the time of acting
    assert entry.participant == participant  # Participant ID
    assert entry.event_ref == "evt_7f2a"  # Event ID
    assert (entry.target_type, entry.target_id) == ("account", str(participant.pk))  # entity ID
    assert entry.terminal_ref == "LAB-07"  # Terminal ID
    assert entry.action == "identity.account_suspended"  # Action (enumerated)
    assert entry.module == "identity"  # derived for FR-AUD-4 filtering
    assert entry.reason == "Repeated misconduct at the lab"
    assert (entry.previous_status, entry.new_status) == ("ACTIVE", "SUSPENDED")
    assert entry.correlation_id == correlation
    assert entry.created_at is not None and entry.created_at.tzinfo is not None  # server time, tz-aware
    assert entry.source_address == "203.0.113.7"
    assert entry.metadata == {"case_number": 3}


@pytest.mark.srs("FR-AUD-2")
def test_actor_type_records_the_permission_exercised(participant):
    proctor = _account("proctor@example.com", role=Role.VOLUNTEER, participant_type=ParticipantType.STAFF)
    entry = service.record(
        AuditAction.LOGIN,
        actor=proctor,
        actor_permission="PROCTOR",
        correlation_id=service.new_correlation_id(),
    )
    assert (entry.actor_role, entry.actor_permission) == (Role.VOLUNTEER, "PROCTOR")


@pytest.mark.srs("FR-AUD-2")
def test_scheduled_jobs_record_SYSTEM_and_unidentified_callers_record_ANONYMOUS():
    system = service.record(AuditAction.PERMISSION_EXPIRED, actor=SYSTEM, correlation_id=uuid.uuid4())
    anonymous = service.record(AuditAction.LOGIN_FAILED, actor=ANONYMOUS, correlation_id=uuid.uuid4())
    assert (system.actor, system.actor_role) == (None, "SYSTEM")
    assert (anonymous.actor, anonymous.actor_role) == (None, "ANONYMOUS")


def test_the_actor_must_always_be_stated_explicitly():
    with pytest.raises(AuditError):
        service.record(AuditAction.LOGIN, actor=None, correlation_id=uuid.uuid4())


def test_only_catalogued_actions_can_be_recorded(participant):
    with pytest.raises(ValueError):
        service.record("identity.made_up", actor=participant, correlation_id=uuid.uuid4())


def test_a_correlation_id_is_required(participant):
    with pytest.raises(AuditError):
        service.record(AuditAction.LOGIN, actor=participant, correlation_id="not-a-uuid")


def test_actions_that_require_a_reason_are_refused_without_one(admin, participant):
    before = set(AuditLog.objects.values_list("pk", flat=True))
    with pytest.raises(AuditError):
        service.record(
            AuditAction.ACCOUNT_SUSPENDED, actor=admin, participant=participant, correlation_id=uuid.uuid4()
        )
    assert set(AuditLog.objects.values_list("pk", flat=True)) == before  # the refused call wrote nothing


def test_a_target_reference_needs_both_its_type_and_its_id(participant):
    with pytest.raises(AuditError):
        service.record(
            AuditAction.LOGIN, actor=participant, target=("account", ""), correlation_id=uuid.uuid4()
        )


def test_the_database_refuses_inconsistent_rows_written_around_the_service(participant):
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditLog.objects.create(
            action="identity.login", actor=None, actor_role=Role.ADMIN, correlation_id=uuid.uuid4()
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditLog.objects.create(
            action="identity.login",
            actor=participant,
            actor_role=Role.PARTICIPANT,
            target_type="account",
            correlation_id=uuid.uuid4(),
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditLog.objects.create(action="NOT AN ACTION", actor_role="SYSTEM", correlation_id=uuid.uuid4())


# --- Transactions (design §3.2): the audit row lives and dies with the business change ---------------------


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_a_record_joins_the_callers_transaction_and_rolls_back_with_it(participant):
    before = set(AuditLog.objects.values_list("pk", flat=True))
    with pytest.raises(RuntimeError), transaction.atomic():
        service.record(AuditAction.LOGIN, actor=participant, correlation_id=uuid.uuid4())
        raise RuntimeError("the business change failed")
    assert set(AuditLog.objects.values_list("pk", flat=True)) == before  # rolled back with the change


# --- FR-RBAC-14m / FR-AUD-1: credentials never enter an audit record ---------------------------------------


@pytest.mark.srs("FR-RBAC-14m", "FR-AUD-1", scope="infrastructure")
@pytest.mark.parametrize(
    "metadata",
    [
        {"password": "hunter2-hunter2"},
        {"temporary_password": "Kq7-x"},
        {"otp": "482913"},
        {"setup_token": "abc"},
        {"details": {"reset_token": "abc"}},
        {"items": [{"Secret": "abc"}]},
    ],
)
def test_metadata_with_a_credential_like_key_is_refused_and_nothing_is_written(participant, metadata):
    before = set(AuditLog.objects.values_list("pk", flat=True))
    with pytest.raises(AuditError) as refused:
        service.record(AuditAction.LOGIN, actor=participant, correlation_id=uuid.uuid4(), metadata=metadata)
    assert "abc" not in str(refused.value) and "482913" not in str(refused.value)  # the value is never echoed
    assert set(AuditLog.objects.values_list("pk", flat=True)) == before  # the refused call wrote nothing


# --- Corrections are compensating entries; the original never changes (TB-49 condition, §2.2.1) -----------


def test_a_correction_is_a_new_entry_and_the_original_is_unchanged(admin, participant):
    original = service.record(
        AuditAction.ACCOUNT_SUSPENDED,
        actor=admin,
        participant=participant,
        reason="Typo in the case number",
        metadata={"case_number": 3},
        correlation_id=uuid.uuid4(),
    )
    before = AuditLog.objects.filter(pk=original.pk).values().get()

    correction = service.record_correction(
        original.audit_id,
        actor=admin,
        reason="The case number was 4, not 3",
        correction={"case_number": 4},
        correlation_id=uuid.uuid4(),
    )

    assert correction.pk != original.pk
    assert correction.action == AuditAction.CORRECTION
    assert (correction.target_type, correction.target_id) == ("audit", str(original.audit_id))
    assert correction.participant == participant  # still retrievable by participant (FR-AUD-4)
    assert correction.metadata == {"correction": {"case_number": 4}}
    assert AuditLog.objects.filter(pk=original.pk).values().get() == before


def test_only_an_admin_may_record_a_correction(admin, participant):
    original = service.record(AuditAction.LOGIN, actor=participant, correlation_id=uuid.uuid4())
    with pytest.raises(AuditError):
        service.record_correction(
            original.audit_id, actor=participant, reason="x", correction={}, correlation_id=uuid.uuid4()
        )


def test_a_correction_needs_a_reason_and_an_existing_original(admin, participant):
    original = service.record(AuditAction.LOGIN, actor=participant, correlation_id=uuid.uuid4())
    with pytest.raises(AuditError):
        service.record_correction(
            original.audit_id, actor=admin, reason="", correction={}, correlation_id=uuid.uuid4()
        )
    with pytest.raises(AuditError):
        service.record_correction(
            uuid.uuid4(), actor=admin, reason="x", correction={}, correlation_id=uuid.uuid4()
        )


def test_a_correction_cannot_smuggle_a_credential(admin, participant):
    original = service.record(AuditAction.LOGIN, actor=participant, correlation_id=uuid.uuid4())
    with pytest.raises(AuditError):
        service.record_correction(
            original.audit_id,
            actor=admin,
            reason="x",
            correction={"password": "p"},
            correlation_id=uuid.uuid4(),
        )


# --- Source address --------------------------------------------------------------------------------------


def test_client_address_comes_from_the_request():
    assert service.client_address(RequestFactory().get("/", REMOTE_ADDR="198.51.100.4")) == "198.51.100.4"
    request = RequestFactory().get("/")
    request.META.pop("REMOTE_ADDR", None)
    assert service.client_address(request) is None
