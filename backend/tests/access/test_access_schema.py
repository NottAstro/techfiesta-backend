"""Permission grants (FR-RBAC-3a, FR-RBAC-3c, FR-RBAC-9; SD-15)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import DatabaseError, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.access.models import GrantablePermission, Permission, PermissionGrant
from apps.accounts.models import Account, AccountState, ParticipantType, Role

pytestmark = pytest.mark.django_db

CHECK_VIOLATION = "23514"


def _staff(email: str, role: str = Role.EVENT_COORDINATOR) -> Account:
    return Account.objects.create_account(
        email,
        full_name="Test Person",
        role=role,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


@pytest.fixture
def admin() -> Account:
    return _staff("admin@example.com", role=Role.ADMIN)


@pytest.fixture
def coordinator() -> Account:
    return _staff("coordinator@example.com")


def _sqlstate(write) -> str | None:
    try:
        with transaction.atomic():
            write()
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None)
    return None


@pytest.mark.srs("FR-RBAC-3a", scope="infrastructure")
def test_the_catalogue_has_four_permissions_and_three_are_grantable():
    assert set(Permission.values) == {"PROCTOR", "SIDEQUEST_MANAGE", "SIDEQUEST_REVIEW", "EVENT_MANAGE"}
    assert set(GrantablePermission.values) == {"PROCTOR", "SIDEQUEST_MANAGE", "SIDEQUEST_REVIEW"}


@pytest.mark.srs("FR-RBAC-3a", scope="infrastructure")
def test_only_grantable_permissions_can_be_stored(admin, coordinator):
    for permission in GrantablePermission.values:
        PermissionGrant.objects.create(account=coordinator, permission=permission, granted_by=admin)
    for refused in ("EVENT_MANAGE", "SUPERUSER"):
        assert (
            _sqlstate(
                lambda p=refused: PermissionGrant.objects.create(
                    account=coordinator, permission=p, granted_by=admin
                )
            )
            == CHECK_VIOLATION
        )


def test_a_revocation_records_both_who_and_when(admin, coordinator):
    now = timezone.now()
    assert (
        _sqlstate(
            lambda: PermissionGrant.objects.create(
                account=coordinator, permission="PROCTOR", granted_by=admin, revoked_at=now
            )
        )
        == CHECK_VIOLATION
    )
    assert (
        _sqlstate(
            lambda: PermissionGrant.objects.create(
                account=coordinator, permission="PROCTOR", granted_by=admin, revoked_by=admin
            )
        )
        == CHECK_VIOLATION
    )
    grant = PermissionGrant.objects.create(
        account=coordinator, permission="PROCTOR", granted_by=admin, revoked_by=admin, revoked_at=now
    )
    assert grant.revoked_at == now


@pytest.mark.srs("FR-RBAC-9", "FR-RBAC-3c", scope="infrastructure")
def test_an_expiry_must_come_after_the_grant(admin, coordinator):
    past = timezone.now() - timedelta(days=1)
    assert (
        _sqlstate(
            lambda: PermissionGrant.objects.create(
                account=coordinator, permission="PROCTOR", granted_by=admin, expires_at=past
            )
        )
        == CHECK_VIOLATION
    )
    grant = PermissionGrant.objects.create(
        account=coordinator,
        permission="PROCTOR",
        granted_by=admin,
        expires_at=timezone.now() + timedelta(hours=4),
    )
    assert grant.expires_at is not None


def test_accounts_named_in_a_grant_cannot_be_deleted(admin, coordinator):
    PermissionGrant.objects.create(account=coordinator, permission="PROCTOR", granted_by=admin)
    with pytest.raises(ProtectedError):
        coordinator.delete()
    with pytest.raises(ProtectedError):
        admin.delete()
