"""The restricted runtime role (FR-DATA-6, FR-DATA-16, FR-LDG-12, FR-AUD-3; approved TB-50).

Infrastructure scope: the ledger and audit tables arrive in later phases (AT-RBAC-14/15 then). These tests
prove the role model those requirements rely on, against the real runtime role.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import ProgrammingError, connection, transaction

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.core import checks
from apps.core.db import privileges

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-DATA-6", "FR-DATA-16", "FR-LDG-12", "FR-AUD-3", scope="infrastructure"),
]

INSUFFICIENT_PRIVILEGE = "42501"


def _execute(statement: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(statement, params)
        return cursor.fetchone() if cursor.description else None


def _refused(statement: str) -> bool:
    """True when PostgreSQL refuses the statement with insufficient_privilege (inside a savepoint)."""
    try:
        with transaction.atomic():
            _execute(statement)
    except ProgrammingError as exc:
        return getattr(exc.__cause__, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
    return False


def test_every_table_is_owned_by_the_owner_role_never_the_runtime_role():
    with connection.cursor() as cursor:
        cursor.execute("SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public'")
        rows = cursor.fetchall()
    assert {"accounts_account", "django_migrations"} <= {table for table, _ in rows}
    assert {owner for _, owner in rows} == {settings.DB_OWNER_ROLE}


def test_runtime_role_privileges_match_the_required_model():
    assert privileges.privilege_problems() == []


def test_runtime_role_cannot_create_alter_drop_or_truncate(as_runtime_role):
    with as_runtime_role():
        assert _refused("CREATE TABLE should_not_exist (id int)")
        assert _refused("ALTER TABLE accounts_account ADD COLUMN injected int")
        assert _refused("DROP TABLE accounts_account")
        assert _refused("TRUNCATE accounts_account")


def test_runtime_role_cannot_grant_itself_more_privileges(as_runtime_role):
    # PostgreSQL answers a GRANT without grant option with a warning, not an error, so assert the outcome:
    # nothing is conferred.
    role = settings.DB_RUNTIME_ROLE
    with as_runtime_role():
        _execute(f"GRANT TRUNCATE ON accounts_account TO {role}")
    assert _execute("SELECT has_table_privilege(%s, 'accounts_account', 'TRUNCATE')", [role])[0] is False


def test_runtime_role_can_read_and_write_ordinary_tables(as_runtime_role):
    with as_runtime_role():
        assert _execute("SELECT current_user")[0] == settings.DB_RUNTIME_ROLE
        account = Account.objects.create_account(
            "runtime@example.com",
            full_name="Runtime Write",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.EXTERNAL,
            state=AccountState.PENDING_OTP,
        )
        Account.objects.filter(pk=account.pk).update(full_name="Runtime Update")
        assert Account.objects.get(pk=account.pk).full_name == "Runtime Update"
        Account.objects.filter(pk=account.pk).delete()
    assert _execute("SELECT current_user")[0] == settings.DB_OWNER_ROLE


def test_registered_append_only_table_refuses_update_delete_and_truncate(as_runtime_role, monkeypatch):
    _execute("CREATE TABLE append_only_probe (id int PRIMARY KEY, note text)")  # rolled back with the test
    monkeypatch.setattr(privileges, "APPEND_ONLY_TABLES", {"append_only_probe"})
    privileges.reconcile_privileges()
    assert privileges.privilege_problems() == []
    with as_runtime_role():
        _execute("INSERT INTO append_only_probe VALUES (1, 'original')")
        assert _execute("SELECT note FROM append_only_probe WHERE id = 1")[0] == "original"
        assert _refused("UPDATE append_only_probe SET note = 'rewritten'")
        assert _refused("DELETE FROM append_only_probe")
        assert _refused("TRUNCATE append_only_probe")
        assert _execute("SELECT note FROM append_only_probe WHERE id = 1")[0] == "original"


def test_privilege_check_reports_an_append_only_table_that_still_allows_mutation(monkeypatch):
    # A new table receives UPDATE/DELETE through the default privileges; registered as append-only but not yet
    # reconciled, the checker must object rather than report compliance.
    _execute("CREATE TABLE append_only_probe (id int)")
    monkeypatch.setattr(privileges, "APPEND_ONLY_TABLES", {"append_only_probe"})
    problems = privileges.privilege_problems()
    assert any("append_only_probe" in problem for problem in problems)


def test_reconciliation_is_idempotent():
    privileges.reconcile_privileges()
    privileges.reconcile_privileges()
    assert privileges.privilege_problems() == []


def test_check_db_privileges_command_succeeds(capsys):
    call_command("check_db_privileges")
    assert "privileges OK" in capsys.readouterr().out


def test_deployment_check_refuses_connecting_as_the_owner_role(monkeypatch):
    owner = SimpleNamespace(
        DATABASES={"default": {"USER": "techfiesta_owner"}}, DB_OWNER_ROLE="techfiesta_owner"
    )
    monkeypatch.setattr(checks, "settings", owner)
    assert [e.id for e in checks.runtime_connects_as_restricted_role(None)] == ["core.E001"]

    runtime = SimpleNamespace(
        DATABASES={"default": {"USER": "techfiesta_app"}}, DB_OWNER_ROLE="techfiesta_owner"
    )
    monkeypatch.setattr(checks, "settings", runtime)
    assert checks.runtime_connects_as_restricted_role(None) == []
