"""Expiry (Task 11, C-7; FR-RBAC-9, AT-RBAC-11, FR-AUD-1 "expiry").

A lapsed grant stops counting at `expires_at` whether or not the sweep has run; the sweep only audits. The
two-connection sweeper races are in `backend/tests_committed/`.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.conf import settings
from django.utils import timezone

from apps.access import selectors, services
from apps.access.models import PermissionGrant
from apps.access.tasks import record_expired_grants
from apps.accounts.models import AccountSession, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.access.helpers import do_grant, grant_audits, lapsed_grant, make_grant, signed_in, staff
from tests.accounts.auth_api import refused

pytestmark = pytest.mark.django_db


@pytest.mark.srs("FR-RBAC-9", scope="infrastructure")  # selector called directly: not AT-RBAC-11 evidence
def test_a_grant_is_refused_exactly_at_its_expiry_and_one_instant_before_it_still_counts():
    # Plan 4.3 section 12.1 (H H-2): `has_permission` requires a context; this test uses NO_CONTEXT.
    NO_CONTEXT = selectors.NO_CONTEXT
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    expiry = timezone.now() + timedelta(hours=1)
    make_grant(holder, admin, expires_at=expiry)
    before = expiry - timedelta(microseconds=1)
    assert selectors.has_permission(holder, "PROCTOR", context=NO_CONTEXT, now=before) is True
    assert (
        selectors.has_permission(holder, "PROCTOR", context=NO_CONTEXT, now=expiry) is False
    )  # exactly at expires_at
    assert (
        selectors.has_permission(holder, "PROCTOR", context=NO_CONTEXT, now=expiry + timedelta(seconds=1))
        is False
    )
    assert selectors.permission_entries(holder, now=expiry) == []


@pytest.mark.srs("AT-RBAC-11", "FR-RBAC-9")
def test_AT_RBAC_11_an_expired_grant_disappears_from_me_and_shows_expired_without_any_revocation():
    """Through real endpoints only: grant with an expiry, see it in `/api/auth/me`, let it lapse, see it gone
    while the session stays and the grants view reports EXPIRED (no revocation, no sweep)."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    admin_api, session = signed_in(admin), signed_in(holder)
    expires = (timezone.now() + timedelta(hours=1)).isoformat()
    created = do_grant(admin_api, holder, expires_at=expires)
    assert created.status_code == 201
    grant_id = created.json()["grant"]["id"]
    assert [p["permission"] for p in session.get("/api/auth/me").json()["account"]["permissions"]] == [
        "PROCTOR"
    ]
    listed = admin_api.get(f"/api/admin/accounts/{holder.pk}/grants").json()["results"]
    assert [(r["id"], r["status"]) for r in listed] == [(grant_id, "ACTIVE")]

    PermissionGrant.objects.filter(pk=grant_id).update(  # time passes
        granted_at=timezone.now() - timedelta(hours=2), expires_at=timezone.now() - timedelta(seconds=1)
    )
    me = session.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["account"]["permissions"] == []  # session kept, grant gone
    listed = admin_api.get(f"/api/admin/accounts/{holder.pk}/grants").json()["results"]
    assert [(r["id"], r["status"], r["revoked_at"]) for r in listed] == [(grant_id, "EXPIRED", None)]
    assert PermissionGrant.objects.get(pk=grant_id).revoked_at is None


@pytest.mark.urls("tests.access.probe_urls")
@pytest.mark.srs("FR-RBAC-9", scope="infrastructure")  # test-only Proctor probe: not AT-RBAC-11 evidence
def test_a_lapsed_grant_is_refused_by_the_probe_for_a_live_session_which_is_kept():
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    grant = make_grant(holder, admin, expires_at=timezone.now() + timedelta(hours=1))
    session = signed_in(holder)
    assert session.get("/probe/proctor").status_code == 200
    PermissionGrant.objects.filter(pk=grant.pk).update(
        granted_at=timezone.now() - timedelta(hours=2), expires_at=timezone.now() - timedelta(seconds=1)
    )  # time passes: the sweep has not run
    refused(session.get("/probe/proctor"), 403, "FORBIDDEN")
    assert session.get("/api/auth/me").status_code == 200  # the session is kept (C-1)
    assert AccountSession.objects.filter(account=holder).count() == 1
    assert session.get("/api/auth/me").json()["account"]["permissions"] == []
    assert session.client.cookies[settings.SESSION_COOKIE_NAME].value


@pytest.mark.srs("FR-RBAC-9", "FR-AUD-1", scope="infrastructure")
def test_the_sweep_writes_exactly_one_audit_row_per_lapse_and_never_again():
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    other = staff(Role.EVENT_COORDINATOR)
    one = lapsed_grant(holder, admin)
    two = lapsed_grant(other, admin, "SIDEQUEST_MANAGE")
    future = make_grant(staff(Role.VOLUNTEER), admin, expires_at=timezone.now() + timedelta(hours=1))
    no_expiry = make_grant(staff(Role.VOLUNTEER), admin)
    session = signed_in(holder)
    before = {g.pk: (g.revoked_at, g.revoked_by_id, g.expires_at) for g in PermissionGrant.objects.all()}

    assert record_expired_grants.apply().get() == 2
    assert record_expired_grants.apply().get() == 0  # idempotent
    assert services.record_expired_grants() == 0

    for grant, holder_account in ((one, holder), (two, other)):
        row = grant_audits(grant.pk, AuditAction.PERMISSION_EXPIRED).get()
        # N-9: a staff holder is not the audit participant; the holder is in metadata
        assert (row.actor_id, row.actor_role, row.participant_id) == (None, "SYSTEM", None)
        assert row.metadata == {
            "holder_account_id": holder_account.pk,
            "account_id": holder_account.pk,
            "permission": grant.permission,
            "expires_at": grant.expires_at.isoformat(),
        }
    assert not grant_audits(future.pk).exists() and not grant_audits(no_expiry.pk).exists()
    after = {g.pk: (g.revoked_at, g.revoked_by_id, g.expires_at) for g in PermissionGrant.objects.all()}
    assert after == before  # no grant column changes
    assert session.get("/api/auth/me").status_code == 200  # no session is touched


@pytest.mark.srs("FR-RBAC-9", "FR-AUD-1", scope="infrastructure")
def test_the_sweep_ignores_revoked_grants_and_skips_one_already_audited():
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    revoked = lapsed_grant(holder, admin)
    PermissionGrant.objects.filter(pk=revoked.pk).update(revoked_by=admin, revoked_at=timezone.now())
    audited = lapsed_grant(staff(Role.VOLUNTEER), admin)
    fresh = lapsed_grant(staff(Role.VOLUNTEER), admin)
    from apps.audit import service as audit  # an expiry row already exists for `audited`

    audit.record(
        AuditAction.PERMISSION_EXPIRED,
        actor=audit.SYSTEM,
        correlation_id=audit.new_correlation_id(),
        target=("permission_grant", str(audited.pk)),
        # N-9: no participant for a staff holder
    )
    assert services.record_expired_grants() == 1
    assert not grant_audits(revoked.pk).exists()
    assert grant_audits(audited.pk, AuditAction.PERMISSION_EXPIRED).count() == 1
    assert grant_audits(fresh.pk, AuditAction.PERMISSION_EXPIRED).count() == 1


def test_a_revoked_then_lapsing_grant_is_never_reported_as_expired():
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    grant = make_grant(holder, admin, expires_at=timezone.now() + timedelta(hours=1))
    api = signed_in(admin)
    assert (
        api.post("/api/admin/permissions/revoke", {"grant_id": grant.pk, "reason": "Done"}).status_code == 200
    )
    PermissionGrant.objects.filter(pk=grant.pk).update(
        granted_at=timezone.now() - timedelta(hours=3), expires_at=timezone.now() - timedelta(hours=1)
    )
    assert services.record_expired_grants() == 0
    assert not grant_audits(grant.pk, AuditAction.PERMISSION_EXPIRED).exists()


def test_the_sweep_is_scheduled_about_every_minute_under_its_documented_name():
    entry = settings.CELERY_BEAT_SCHEDULE["record-expired-grants"]
    assert (entry["task"], entry["schedule"]) == ("access.record_expired_grants", 60.0)
    assert record_expired_grants.name == "access.record_expired_grants"


def test_the_expiry_lock_key_is_distinct_from_the_active_admin_key():
    from apps.accounts import admin_set

    assert services.EXPIRY_LOCK_KEY != admin_set.ADMIN_SET_LOCK_KEY
    assert services.EXPIRY_LOCK_NAME == "techfiesta.access.grant_expiry"
    assert AuditLog.objects.filter(action=AuditAction.PERMISSION_EXPIRED).count() == 0
