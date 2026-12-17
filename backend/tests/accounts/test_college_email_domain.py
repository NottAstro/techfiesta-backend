"""Owner decision of 17 December 2026, 17:15 (addendum 4.13c, D1 and D2): the college email domain."""

from __future__ import annotations

import pytest
from django.conf import settings

from apps.accounts.email_domain import is_college_email
from apps.accounts.models import Account, Role
from apps.accounts.services import first_admin
from tests.accounts.auth_api import PASSWORD, Api, account, campus, nmims_body
from tests.accounts.profile_api import patch

pytestmark = pytest.mark.django_db
BAD = ["a@gmail.com", "a@nmims.edu", "a@mail.nmims.in", "a@xnmims.in", "a@nmims.in.example.com"]


def _client(person) -> Api:
    api = Api()
    assert api.login(person.email).status_code == 200
    return api


def test_the_domain_is_exact_case_insensitive_and_configurable(settings):
    assert settings.NMIMS_EMAIL_DOMAIN == "nmims.in"
    assert is_college_email("A.Student@NMIMS.IN")
    assert not any(is_college_email(value) for value in [*BAD, "@nmims.in", "a@b@nmims.in"])
    settings.NMIMS_EMAIL_DOMAIN = "example.edu"
    assert is_college_email("a@example.edu") and not is_college_email("a@nmims.in")


@pytest.mark.parametrize("email", BAD)
def test_nmims_signup_refuses_another_domain_alike_for_a_taken_and_a_free_address(email):
    campus()
    free = Api().post("/api/auth/signup/nmims", nmims_body(email=email))
    Account.objects.create_account(
        email, password=PASSWORD, role=Role.VOLUNTEER, participant_type="STAFF", state="ACTIVE", full_name="X"
    )
    taken = Api().post("/api/auth/signup/nmims", nmims_body(email=email))
    assert free.status_code == taken.status_code == 400
    assert free.json()["errors"] == taken.json()["errors"]
    assert settings.NMIMS_EMAIL_DOMAIN in free.json()["errors"]["email"]


def test_an_nmims_participant_changes_email_only_to_the_college_domain():
    person = account(sap="70009999")  # existing, on another domain: not locked out
    api = _client(person)
    response = patch(api, {"email": "new@gmail.com", "current": PASSWORD})
    assert response.status_code == 400 and "nmims.in" in response.json()["errors"]["email"]
    ok = patch(api, {"email": "new@nmims.in", "current": PASSWORD})
    assert ok.status_code == 200, ok.content


def test_an_admin_has_no_email_change_route_that_could_leave_the_domain():
    response = patch(_client(account(role=Role.ADMIN)), {"email": "new@gmail.com", "current": PASSWORD})
    assert response.status_code == 403


def test_an_external_participant_changes_to_any_domain():
    api = _client(account())
    response = patch(api, {"email": "new@gmail.com", "current": PASSWORD})
    assert response.status_code == 200, response.content


def test_a_new_admin_needs_the_college_domain_and_other_roles_do_not():
    api = _client(account(role=Role.ADMIN))  # an existing Admin on another domain still works
    body = {"name": "Second Admin", "role": Role.ADMIN}
    refused = api.post("/api/admin/accounts", body | {"email": "vp@gmail.com"})
    assert refused.status_code == 400 and "nmims.in" in refused.json()["errors"]["email"]
    assert not Account.objects.filter(email="vp@gmail.com").exists()
    assert api.post("/api/admin/accounts", body | {"email": "vp@nmims.in"}).status_code == 201
    vendor = {"name": "Stall Vendor", "role": Role.VENDOR, "email": "vendor@gmail.com"}
    assert api.post("/api/admin/accounts", vendor).status_code == 201


def test_promotion_to_admin_needs_the_college_domain():
    api = _client(account(role=Role.ADMIN))
    person = account(role=Role.VOLUNTEER)
    url = f"/api/admin/accounts/{person.pk}/role"
    response = api.post(url, {"role": Role.ADMIN, "reason": "Promotion"})
    assert response.status_code == 400 and "nmims.in" in response.json()["errors"]["role"]
    person.refresh_from_db()
    assert person.role == Role.VOLUNTEER
    Account.objects.filter(pk=person.pk).update(email="promoted@nmims.in")
    assert api.post(url, {"role": Role.ADMIN, "reason": "Promotion"}).status_code == 200


def test_the_first_admin_needs_the_college_domain():
    with pytest.raises(first_admin.FirstAdminRefused, match="nmims.in"):
        first_admin.create_first_admin("president@gmail.com", "President")
    assert not Account.objects.filter(role=Role.ADMIN).exists()
    assert first_admin.create_first_admin("president@nmims.in", "President").role == Role.ADMIN
