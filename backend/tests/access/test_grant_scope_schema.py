# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""`access.0002` against the real database (plan 4.3 section 4; C 4.3-2, C 4.3-6, C 4.3-7, E-30, H H-3).

The column and its partial index, the exclusion constraint `access_grant_one_live_per_scope`, and the reverse
guard. Everything runs inside the test's transaction on the throwaway database and is rolled back."""

from __future__ import annotations

import importlib
from datetime import timedelta

import pytest
from django.db import DatabaseError, IntegrityError, connection, models, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.access.models import PermissionGrant
from apps.accounts.integrity import constraint_name
from apps.accounts.models import Role
from tests.access.helpers import make_grant, sidequest_event, staff

pytestmark = pytest.mark.django_db

CONSTRAINT = "access_grant_one_live_per_scope"
EXCLUSION_VIOLATION = "23P01"


def _scalar(statement: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(statement, params)
        row = cursor.fetchone()
    return row[0] if row else None


def _violation(**fields) -> tuple[str | None, str | None]:
    """(SQLSTATE, constraint name) when the grant is refused, else (None, None)."""
    try:
        with transaction.atomic():
            PermissionGrant.objects.create(**fields)
    except IntegrityError as exc:
        return getattr(exc.__cause__, "sqlstate", None), constraint_name(exc)
    return None, None


@pytest.fixture
def people():
    return staff(Role.ADMIN), staff(Role.VOLUNTEER)


# --- The column and its index (C 4.3-7) -------------------------------------------------------------------


def test_the_scope_column_is_a_nullable_protected_foreign_key_with_only_a_partial_index():
    """Mutation caught: a full default index (`db_index=True`), or a column that is not nullable."""
    field = PermissionGrant._meta.get_field("scope_event")
    assert (field.null, field.column, field.db_index) == (True, "scope_event_id", False)
    assert field.remote_field.on_delete is models.PROTECT
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'access_permissiongrant'"
        )
        indexes = dict(cursor.fetchall())
    assert "WHERE (scope_event_id IS NOT NULL)" in indexes["access_grant_scope_event_idx"]
    on_scope = [name for name, definition in indexes.items() if "(scope_event_id)" in definition]
    assert on_scope == ["access_grant_scope_event_idx"]  # no second, full index on the column
    assert _scalar("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'") == 1


def test_the_migration_ends_with_the_reverse_guard_and_the_constraint_is_run_sql():
    """C 4.3-2 / H H-3: the guard is the LAST operation, so a reversal runs it first. Mutation caught: put
    another operation after it, or drop it."""
    module = importlib.import_module("apps.access.migrations.0002_grant_scope_event")
    operations = module.Migration.operations
    last = operations[-1]
    assert last.__class__.__name__ == "RunSQL" and last.sql == last.noop
    assert "cannot be reversed while scoped grants exist" in last.reverse_sql
    assert CONSTRAINT in operations[-2].sql and CONSTRAINT in operations[-2].reverse_sql
    assert [dep for dep in module.Migration.dependencies] == [
        ("access", "0001_initial"),
        ("events", "0001_initial"),
    ]


# --- The exclusion constraint (E-30, C 4.3-6) -------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_a_second_live_grant_for_the_same_account_permission_and_scope_is_refused_by_the_database(people):
    """Raw rows, no service: the backstop alone. Mutation caught: leave the scope out of the constraint, or
    compare the NULL scope as distinct from itself (two unscoped grants would then coexist)."""
    admin, holder = people
    event, other = sidequest_event(admin), sidequest_event(admin)
    for scope in (None, event):
        make_grant(holder, admin, scope_event=scope)
        state, name = _violation(account=holder, permission="PROCTOR", granted_by=admin, scope_event=scope)
        assert (state, name) == (EXCLUSION_VIOLATION, CONSTRAINT), scope
    # A different event, a different permission, another holder, and unscoped beside scoped all coexist.
    assert _violation(account=holder, permission="PROCTOR", granted_by=admin, scope_event=other) == (
        None,
        None,
    )
    assert _violation(account=holder, permission="SIDEQUEST_REVIEW", granted_by=admin) == (None, None)
    assert _violation(account=staff(Role.VOLUNTEER), permission="PROCTOR", granted_by=admin) == (None, None)


def test_a_revoked_or_expired_grant_never_blocks_a_new_one_and_a_live_one_with_an_expiry_does(people):
    """Mutation caught: treat 'not revoked' as live (an expired, unrevoked grant would block)."""
    admin, holder = people
    now = timezone.now()
    # Two past grants whose live periods do not overlap each other (two overlapping ones could never both
    # exist: the constraint under test refuses the second).
    make_grant(
        holder, admin, granted_at=now - timedelta(hours=5), expires_at=now - timedelta(hours=4)
    )  # lapsed
    make_grant(
        holder,
        admin,
        granted_at=now - timedelta(hours=3),
        revoked_by=admin,
        revoked_at=now - timedelta(minutes=30),
    )  # revoked
    assert _violation(account=holder, permission="PROCTOR", granted_by=admin) == (None, None)
    # It is live now (no expiry): a further one is refused. A grant with a future expiry is live too.
    state, name = _violation(
        account=holder, permission="PROCTOR", granted_by=admin, expires_at=now + timedelta(days=1)
    )
    assert (state, name) == (EXCLUSION_VIOLATION, CONSTRAINT)


def test_a_revocation_stamped_before_the_grant_time_is_clamped_not_an_error(people):
    """Clock skew between the application (`revoked_at`) and the database (`granted_at`): the upper bound is
    clamped to `granted_at`. Mutation caught: drop the GREATEST (the range constructor would raise)."""
    admin, holder = people
    now = timezone.now()
    assert _violation(
        account=holder,
        permission="PROCTOR",
        granted_by=admin,
        granted_at=now,
        revoked_by=admin,
        revoked_at=now - timedelta(seconds=5),
    ) == (None, None)
    assert _violation(account=holder, permission="PROCTOR", granted_by=admin) == (None, None)


# --- The reverse guard (C 4.3-2 / H H-3) ------------------------------------------------------------------


def test_the_reverse_guard_locks_the_table_before_it_looks():
    """4.3 security review L-3: without the lock, a scoped grant committing between the check and DROP COLUMN
    would become platform-wide. Mutation caught: remove the LOCK TABLE or move it after the check."""
    guard = importlib.import_module("apps.access.migrations.0002_grant_scope_event").GUARD
    lock = guard.index("LOCK TABLE access_permissiongrant IN SHARE MODE")
    assert lock < guard.index("IF EXISTS")


def _migrate(targets) -> None:
    # Django's foreign keys are DEFERRABLE INITIALLY DEFERRED: the rows this test inserted leave pending
    # trigger events, and PostgreSQL refuses ALTER TABLE on a table that has them. Fire them first.
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    MigrationExecutor(connection).migrate(targets)


def _migrate_to_latest() -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


def _column_exists() -> bool:
    return bool(
        _scalar(
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_name = 'access_permissiongrant' AND column_name = 'scope_event_id'"
        )
    )


@pytest.mark.parametrize("revoked", [False, True], ids=["live", "revoked"])
def test_reversing_access_0002_is_refused_while_any_grant_is_scoped_and_allowed_when_none_is(revoked):
    """Mutation caught: no guard (the column would drop and every scoped grant, live or revoked, would lose
    its event and become platform-wide). Forward and back twice when no row is scoped."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    event = sidequest_event(admin)
    extra = {"revoked_by": admin, "revoked_at": timezone.now()} if revoked else {}
    grant = make_grant(holder, admin, scope_event=event, **extra)
    try:
        with pytest.raises(DatabaseError, match="cannot be reversed while scoped grants exist"):
            _migrate([("access", "0001_initial")])
        # Deliberate change (4.8a): access.0003 sits above 0002, so its reversal committed before 0002's guard
        # refused; bring it forward again before anything reads the model.
        _migrate_to_latest()
        assert _column_exists()  # the refusal left the column (and the row) alone
        assert PermissionGrant.objects.get(pk=grant.pk).scope_event_id == event.pk
        PermissionGrant.objects.filter(pk=grant.pk).delete()  # no scoped row left
        for _ in range(2):
            _migrate([("access", "0001_initial")])
            assert not _column_exists()
            assert _scalar("SELECT 1 FROM pg_constraint WHERE conname = %s", [CONSTRAINT]) is None
            _migrate_to_latest()
            assert _column_exists()
            assert _scalar("SELECT 1 FROM pg_constraint WHERE conname = %s", [CONSTRAINT]) == 1
    finally:
        _migrate_to_latest()
