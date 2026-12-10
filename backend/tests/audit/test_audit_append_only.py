"""Audit records can never be updated or deleted (FR-AUD-3, FR-DATA-16, FR-RBAC-13).

Two layers, both proven against the real database roles:
  * privileges (SRS-required): the runtime role has only INSERT and SELECT on the audit table;
  * a row trigger (TB-49, approved): UPDATE and DELETE are refused for every role, the owner included.
"""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from apps.audit import service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.audit.service import SYSTEM
from apps.core.db import privileges

pytestmark = pytest.mark.django_db

INSUFFICIENT_PRIVILEGE = "42501"
RESTRICT_VIOLATION = "23001"


def _sqlstate(statement: str, params=()) -> str | None:
    """Run a statement inside a savepoint; return PostgreSQL's SQLSTATE if refused, else None."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None)
    return None


@pytest.fixture
def entry() -> AuditLog:
    return service.record(AuditAction.PERMISSION_EXPIRED, actor=SYSTEM, correlation_id=uuid.uuid4())


def _unchanged(entry: AuditLog) -> bool:
    current = AuditLog.objects.filter(pk=entry.pk).values("reason", "action").first()
    return current == {"reason": entry.reason, "action": entry.action}


@pytest.mark.srs("FR-AUD-3", "FR-DATA-16")
@pytest.mark.srs("FR-RBAC-13", scope="infrastructure")  # the ledger half arrives in Phase 4.4 (AT-RBAC-14)
def test_AT_RBAC_15_the_application_role_cannot_update_delete_or_truncate_audit_records(
    entry, as_runtime_role
):
    with as_runtime_role():
        update = "UPDATE audit_auditlog SET reason = 'rewritten' WHERE id = %s"
        assert _sqlstate(update, [entry.pk]) == INSUFFICIENT_PRIVILEGE
        assert _sqlstate("DELETE FROM audit_auditlog WHERE id = %s", [entry.pk]) == INSUFFICIENT_PRIVILEGE
        assert _sqlstate("TRUNCATE audit_auditlog") == INSUFFICIENT_PRIVILEGE
        # The same refusal reaches the ORM: no application code path can delete an audit record.
        with pytest.raises(DatabaseError), transaction.atomic():
            AuditLog.objects.filter(pk=entry.pk).delete()
    assert _unchanged(entry)


@pytest.mark.srs("FR-AUD-3")
def test_the_application_role_can_still_write_and_read_audit_records(as_runtime_role):
    with as_runtime_role():
        written = service.record(AuditAction.PERMISSION_EXPIRED, actor=SYSTEM, correlation_id=uuid.uuid4())
        assert AuditLog.objects.filter(pk=written.pk).exists()


@pytest.mark.srs("FR-AUD-3")
def test_even_the_owner_role_cannot_update_or_delete_an_audit_record(entry):
    # Tests connect as the migration-owner role; only the TB-49 trigger stops it.
    assert (
        _sqlstate("UPDATE audit_auditlog SET reason = 'rewritten' WHERE id = %s", [entry.pk])
        == RESTRICT_VIOLATION
    )
    assert _sqlstate("DELETE FROM audit_auditlog WHERE id = %s", [entry.pk]) == RESTRICT_VIOLATION
    assert _unchanged(entry)


@pytest.mark.srs("FR-AUD-3")
def test_even_the_owner_role_cannot_truncate_the_audit_table(entry):
    # TRUNCATE fires no row triggers; the statement-level trigger (0002) refuses it for every role.
    # The fixture's insert left a deferred foreign-key check pending in this transaction, and PostgreSQL
    # refuses TRUNCATE outright (55006) while one is pending. Fire the checks first so the statement reaches
    # the trigger, as it would in a fresh owner session.
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    assert _sqlstate("TRUNCATE audit_auditlog") == RESTRICT_VIOLATION
    assert AuditLog.objects.filter(pk=entry.pk).exists()


@pytest.mark.srs("FR-AUD-3", "FR-DATA-16")
def test_the_runtime_role_cannot_truncate_the_audit_table(entry, as_runtime_role):
    with as_runtime_role():
        assert _sqlstate("TRUNCATE audit_auditlog") == INSUFFICIENT_PRIVILEGE
    assert AuditLog.objects.filter(pk=entry.pk).exists()


def test_both_protective_triggers_are_installed():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname FROM pg_trigger WHERE tgrelid = 'audit_auditlog'::regclass AND NOT tgisinternal"
        )
        assert {row[0] for row in cursor.fetchall()} == {
            "audit_auditlog_append_only",
            "audit_auditlog_no_truncate",
        }


@pytest.mark.srs("FR-DATA-16")
def test_the_audit_table_is_registered_append_only_and_the_privilege_model_holds():
    assert "audit_auditlog" in privileges.APPEND_ONLY_TABLES
    assert privileges.privilege_problems() == []


@pytest.mark.srs("FR-DATA-17")
def test_indexes_support_retrieval_by_actor_participant_correlation_action_module_and_date():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT a.attname
              FROM pg_index i
              JOIN pg_class t ON t.oid = i.indrelid
              JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0]
             WHERE t.relname = 'audit_auditlog'
            """
        )
        leading_columns = {row[0] for row in cursor.fetchall()}
    assert {
        "actor_id",
        "participant_id",
        "correlation_id",
        "action",
        "module",
        "created_at",
    } <= leading_columns
