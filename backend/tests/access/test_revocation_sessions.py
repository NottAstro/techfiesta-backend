"""Revocation ends the holder's sessions; a grant leaves them alone (Task 11, C-1; FR-RBAC-16, NFR-SEC-2).

AT-RBAC-10 is proven against a test-only Proctor-gated probe (`tests.access.probe_urls`) at
`scope="infrastructure"` until Proctor endpoints exist in Phase 4.8 (master plan R11). The session half of
NFR-SEC-2 for revocation goes through the real revoke endpoint.
"""

from __future__ import annotations

import pytest
from django.conf import settings

from apps.accounts.models import AccountSession, Role
from tests.access.helpers import do_grant, do_revoke, make_grant, signed_in, staff
from tests.accounts.auth_api import PASSWORD, Api, refused

pytestmark = pytest.mark.django_db

PROBE = "/probe/proctor"


@pytest.mark.srs("AT-RBAC-10")
@pytest.mark.urls("tests.access.probe_urls")
@pytest.mark.srs("AT-RBAC-10", "FR-RBAC-16", scope="infrastructure")
def test_a_revoked_proctor_is_refused_on_the_next_request_and_a_replayed_cookie_fails():
    admin = staff(Role.ADMIN)
    holder = staff(Role.VOLUNTEER)
    admin_api = signed_in(admin)
    grant_id = do_grant(admin_api, holder).json()["grant"]["id"]
    refused(signed_in(staff(Role.VOLUNTEER)).get(PROBE), 403, "FORBIDDEN")  # no grant: refused
    session = signed_in(holder)
    cookie = session.session_key
    assert session.get(PROBE).status_code == 200  # allowed
    assert do_revoke(admin_api, grant_id).status_code == 200  # revoke
    refused(session.get(PROBE), 401, "AUTHENTICATION_REQUIRED")  # 401: the session is gone
    replay = Api()
    replay.client.cookies[settings.SESSION_COOKIE_NAME] = cookie
    refused(replay.get(PROBE), 401, "AUTHENTICATION_REQUIRED")  # a replayed cookie is refused
    again = signed_in(holder)  # sign in again
    refused(again.get(PROBE), 403, "FORBIDDEN")  # 403: the signed-in account no longer holds it
    assert again.get("/api/auth/me").json()["account"]["permissions"] == []


@pytest.mark.srs("NFR-SEC-2")
@pytest.mark.srs("FR-RBAC-16", scope="infrastructure")  # the Proctor-gated endpoints arrive in Phase 4.8
def test_a_revocation_ends_every_session_of_the_holder_and_keeps_the_actors():
    admin = staff(Role.ADMIN)
    holder = staff(Role.EVENT_COORDINATOR)
    bystander = staff(Role.EVENT_COORDINATOR)
    admin_api = signed_in(admin)
    admin_other = signed_in(admin)
    bystander_api = signed_in(bystander)
    sessions = [signed_in(holder) for _ in range(3)]
    grant = make_grant(holder, admin)
    assert AccountSession.objects.filter(account=holder).count() == 3
    assert do_revoke(admin_api, grant.pk).status_code == 200
    assert not AccountSession.objects.filter(account=holder).exists()
    for api in sessions:
        refused(api.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    for api in (admin_api, admin_other, bystander_api):  # the actor and other accounts keep theirs
        assert api.get("/api/auth/me").status_code == 200
    assert Api().login(holder.email, PASSWORD).status_code == 200  # the account itself is fine


def test_a_grant_leaves_the_holders_sessions_alone():
    admin = staff(Role.ADMIN)
    holder = staff(Role.VOLUNTEER)
    session = signed_in(holder)
    assert do_grant(signed_in(admin), holder).status_code == 201
    me = session.get("/api/auth/me")
    assert me.status_code == 200
    assert [p["permission"] for p in me.json()["account"]["permissions"]] == ["PROCTOR"]  # live at once


def test_a_refused_revocation_ends_no_session():
    admin = staff(Role.ADMIN)
    holder = staff(Role.VOLUNTEER)
    session = signed_in(holder)
    revoked = make_grant(holder, admin)
    admin_api = signed_in(admin)
    assert do_revoke(admin_api, revoked.pk).status_code == 200
    again = signed_in(holder)
    refused(do_revoke(admin_api, revoked.pk), 400, "VALIDATION_FAILED")  # not live
    refused(do_revoke(admin_api, 99999999), 404, "NOT_FOUND")
    assert again.get("/api/auth/me").status_code == 200
    assert session.get("/api/auth/me").status_code == 401  # ended by the first, successful revoke
