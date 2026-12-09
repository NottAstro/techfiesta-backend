"""The grants view's additive `effective` flag (M-1; FR-RBAC-3d, FR-RBAC-16).

`effective` comes from the single effective-grant selector, so it can be false while `status` (the row alone)
says ACTIVE: a suspended holder, a role that may not hold the permission, a Volunteer not yet set up.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import AccountState, Role, SecurityState
from tests.access.helpers import lapsed_grant, make_grant, signed_in, staff
from tests.accounts.auth_api import account

pytestmark = pytest.mark.django_db


def _listed(admin, holder) -> dict[int, dict]:
    body = signed_in(admin).get(f"/api/admin/accounts/{holder.pk}/grants").json()
    assert body["ok"] is True
    return {entry["id"]: entry for entry in body["results"]}


@pytest.mark.srs("FR-RBAC-3d", scope="infrastructure")
def test_a_live_grant_of_an_eligible_holder_is_effective():
    admin = staff(Role.ADMIN)
    holder = staff(Role.EVENT_COORDINATOR)
    live = make_grant(holder, admin, "PROCTOR")
    future = make_grant(holder, admin, "SIDEQUEST_MANAGE", expires_at=timezone.now() + timedelta(hours=1))
    listed = _listed(admin, holder)
    assert listed[live.pk]["effective"] is True and listed[live.pk]["status"] == "ACTIVE"
    assert listed[future.pk]["effective"] is True


@pytest.mark.srs("FR-RBAC-3d", scope="infrastructure")
def test_a_revoked_or_expired_grant_is_not_effective():
    admin = staff(Role.ADMIN)
    holder = staff(Role.EVENT_COORDINATOR)
    revoked = make_grant(holder, admin, "PROCTOR", revoked_by=admin, revoked_at=timezone.now())
    expired = lapsed_grant(holder, admin, "SIDEQUEST_REVIEW")
    listed = _listed(admin, holder)
    assert listed[revoked.pk]["effective"] is False and listed[revoked.pk]["status"] == "REVOKED"
    assert listed[expired.pk]["effective"] is False and listed[expired.pk]["status"] == "EXPIRED"


@pytest.mark.srs("FR-RBAC-3d", scope="infrastructure")
def test_a_grant_the_holders_role_may_not_hold_is_not_effective_though_its_status_is_active():
    admin = staff(Role.ADMIN)
    # A Coin Manager may not hold PROCTOR; the grant is written directly, as a role change would leave it.
    holder = staff(Role.COIN_MANAGER)
    grant = make_grant(holder, admin, "PROCTOR")
    entry = _listed(admin, holder)[grant.pk]
    assert entry["status"] == "ACTIVE"
    assert entry["effective"] is False


@pytest.mark.srs("FR-RBAC-3d", scope="infrastructure")
def test_a_suspended_holders_and_an_unfinished_volunteers_grant_are_not_effective():
    admin = staff(Role.ADMIN)
    suspended = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    grant = make_grant(suspended, admin, "PROCTOR")
    assert _listed(admin, suspended)[grant.pk]["effective"] is False

    unfinished = account(role=Role.VOLUNTEER, security=SecurityState.MUST_CHANGE_PASSWORD)
    other = make_grant(unfinished, admin, "PROCTOR")
    assert _listed(admin, unfinished)[other.pk]["effective"] is False
