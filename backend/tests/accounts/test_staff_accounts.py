"""Staff account creation and listing (Phase 2 Task 10, checkpoint T10-A), through the real endpoints.

FR-RBAC-1, FR-RBAC-2 / FR-RBAC-7 (Admin creation half; no self-registration is T10-E), FR-RBAC-14a,
FR-RBAC-14d, AT-ACC-36; TB-32, OD-11, I-13; D-4, D-5, D-9 of the Task 10 plan.
"""

from __future__ import annotations

import json
import re

import pytest
from django.core import mail
from django.db import IntegrityError, connection, transaction

from apps.access.models import PermissionGrant
from apps.accounts.models import Account, AccountState, ParticipantType, Role, SecurityState
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
URL = "/api/admin/accounts"
STAFF_ROLES = [r for r in Role.values if r != Role.PARTICIPANT]
SUMMARY_KEYS = {
    "id", "name", "email", "phone", "role", "participant_type", "state", "security_state", "unique_user_id",
    "created_at", "is_self",
}  # fmt: skip


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _as(role: str) -> Api:
    api = Api()
    assert api.login(account(role=role).email).status_code == 200
    return api


def _body(**overrides) -> dict:
    return {"name": "Meera Iyer", "email": "meera.iyer@techfiesta.test", "role": Role.VOLUNTEER, **overrides}


def _audits(account_id: int):
    return AuditLog.objects.filter(target_type="account", target_id=str(account_id)).order_by("id")


# --- Creation (FR-RBAC-2, FR-RBAC-7, FR-RBAC-14a, FR-RBAC-14d; TB-32, I-13) ---------------------------------


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7", scope="infrastructure")  # no-self-registration half: T10-E
@pytest.mark.parametrize("role", STAFF_ROLES)
def test_an_admin_creates_every_staff_role_pending_setup_with_an_unusable_password(role, sent):
    admin = _as(Role.ADMIN)
    response = sent(lambda: admin.post(URL, _body(role=role, email=f"{role.lower()}@techfiesta.test")))
    assert response.status_code == 201, response.content
    summary = response.json()["account"]
    assert set(summary) == SUMMARY_KEYS
    assert (summary["role"], summary["participant_type"], summary["state"], summary["security_state"]) == (
        role,
        ParticipantType.STAFF,
        AccountState.ACTIVE,
        SecurityState.PENDING_PASSWORD_SETUP,
    )
    created = Account.objects.get(pk=summary["id"])
    assert not created.has_usable_password() and summary["unique_user_id"] is None


@pytest.mark.srs("FR-RBAC-14a", "FR-RBAC-14d", "AT-ACC-36")
def test_AT_ACC_36_a_staff_account_is_created_with_a_setup_link_and_admin_never_sees_a_password(sent):
    admin = _as(Role.ADMIN)
    response = sent(lambda: admin.post(URL, _body(role=Role.COIN_MANAGER)))
    assert response.status_code == 201
    assert set(response.json()["account"]) == SUMMARY_KEYS  # no password, token or link field to see
    created = Account.objects.get(email="meera.iyer@techfiesta.test")
    assert created.security_state == SecurityState.PENDING_PASSWORD_SETUP
    message = mail.outbox[-1]
    assert message.to == [created.email]
    token = re.search(r"\?token=([A-Za-z0-9_-]+)", message.body).group(1)
    assert token not in response.content.decode()  # the link went to the staff member only
    refused(Api().login(created.email, PASSWORD), 401, "PASSWORD_SETUP_PENDING")  # FR-RBAC-14d
    new = "a password of my own"
    setup = {"setup_token": token, "new_password": new, "new_password_confirm": new}
    assert Api().post("/api/auth/password/setup", setup).status_code == 200
    assert Api().login(created.email, new).status_code == 200


@pytest.mark.srs("FR-RBAC-14m", scope="infrastructure")  # held at Partial until T10-E (SD-69)
def test_creation_is_audited_once_with_the_setup_link_issue_and_no_credential(sent):
    admin = _as(Role.ADMIN)
    summary = sent(lambda: admin.post(URL, _body())).json()["account"]
    entries = list(_audits(summary["id"]))
    assert [e.action for e in entries] == [AuditAction.ACCOUNT_CREATED, AuditAction.SETUP_LINK_ISSUED]
    created, issued = entries
    assert created.correlation_id == issued.correlation_id
    assert created.actor.role == Role.ADMIN and created.metadata == {
        "role": "VOLUNTEER",
        "mechanism": "setup_link",
    }
    assert (created.new_status, issued.new_status) == (
        AccountState.ACTIVE,
        SecurityState.PENDING_PASSWORD_SETUP,
    )
    assert created.source_address == "127.0.0.1"
    token = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
    assert token not in json.dumps(list(AuditLog.objects.values()), default=str)
    email = EmailLog.objects.get(account_id=summary["id"])
    assert (email.template, email.trigger, email.correlation_id) == (
        "staff_setup_link",
        "staff.created",
        created.correlation_id,
    )


def test_creation_is_one_transaction_with_its_audit_and_email(monkeypatch):
    from apps.accounts.services import staff_accounts

    def broken(*args, **kwargs):
        raise RuntimeError("audit store down")

    admin = _as(Role.ADMIN)
    monkeypatch.setattr(staff_accounts.audit, "record", broken)
    refused(admin.post(URL, _body()), 500, "SERVER_ERROR")
    assert not Account.objects.filter(email="meera.iyer@techfiesta.test").exists()
    assert not EmailLog.objects.filter(recipient="meera.iyer@techfiesta.test").exists()


# --- Event Coordinator: Volunteers only (OD-11) -------------------------------------------------------------


def test_an_event_coordinator_creates_volunteers(sent):
    response = sent(lambda: _as(Role.EVENT_COORDINATOR).post(URL, _body()))
    assert response.status_code == 201 and response.json()["account"]["role"] == Role.VOLUNTEER
    created = AuditLog.objects.get(
        action=AuditAction.ACCOUNT_CREATED, target_id=str(response.json()["account"]["id"])
    )
    assert created.actor_role == Role.EVENT_COORDINATOR


@pytest.mark.parametrize("role", [r for r in STAFF_ROLES if r != Role.VOLUNTEER])
def test_an_event_coordinator_cannot_create_any_other_role(role):
    body = refused(_as(Role.EVENT_COORDINATOR).post(URL, _body(role=role)), 403, "FORBIDDEN")
    assert body["message"] == "You may not create an account with this role."
    assert not Account.objects.filter(email="meera.iyer@techfiesta.test").exists()
    assert not AuditLog.objects.filter(action=AuditAction.ACCOUNT_CREATED).exists()


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7", scope="infrastructure")
@pytest.mark.parametrize(
    "role", [Role.VOLUNTEER, Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.VENDOR, Role.PARTICIPANT]
)
def test_no_other_role_can_create_or_list_accounts(role):
    caller = _as(role)
    refused(caller.post(URL, _body(role=Role.VENDOR)), 403, "FORBIDDEN")
    refused(caller.get(URL), 403, "FORBIDDEN")
    assert not Account.objects.filter(email="meera.iyer@techfiesta.test").exists()


def test_anonymous_callers_must_sign_in_and_csrf_is_required():
    refused(Api().post(URL, _body()), 401, "AUTHENTICATION_REQUIRED")
    refused(Api().get(URL), 401, "AUTHENTICATION_REQUIRED")
    refused(_as(Role.ADMIN).post(URL, _body(), csrf=False), 403, "FORBIDDEN")
    assert not Account.objects.filter(email="meera.iyer@techfiesta.test").exists()


def test_a_signed_in_coordinator_demoted_mid_session_loses_access_on_the_next_request():
    coordinator = account(role=Role.EVENT_COORDINATOR)
    api = Api()
    api.login(coordinator.email)
    assert api.get(URL).status_code == 200
    Account.objects.filter(pk=coordinator.pk).update(role=Role.VOLUNTEER)
    refused(api.get(URL), 403, "FORBIDDEN")  # role read fresh per request (FR-RBAC-16, FR-DATA-28)


# --- Validation (FR-RBAC-1, D-9) ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("override", "field"),
    [
        ({"role": Role.PARTICIPANT}, "role"),
        ({"role": "SUPERUSER"}, "role"),
        ({"role": [Role.ADMIN, Role.VOLUNTEER]}, "role"),
        ({"role": None}, "role"),
        ({"name": "A"}, "name"),
        ({"email": "not-an-email"}, "email"),
        ({"phone": "12345"}, "phone"),
        ({"phone": "5876543210"}, "phone"),
        ({"password": "chosen-by-admin"}, "password"),
        ({"security_state": "NONE"}, "security_state"),
        ({"state": "SUSPENDED"}, "state"),
        ({"roles": [Role.ADMIN]}, "roles"),
    ],
)
def test_invalid_creation_payloads_are_refused_per_field_and_create_nothing(override, field):
    body = refused(_as(Role.ADMIN).post(URL, _body(**override)), 400, "VALIDATION_FAILED")
    assert field in body["errors"]
    assert not Account.objects.filter(email="meera.iyer@techfiesta.test").exists()


def test_a_missing_role_is_refused():
    body = _body()
    del body["role"]
    assert "role" in refused(_as(Role.ADMIN).post(URL, body), 400, "VALIDATION_FAILED")["errors"]


def test_an_email_already_registered_is_refused_whatever_its_case(sent):
    admin = _as(Role.ADMIN)
    taken = account()
    body = refused(admin.post(URL, _body(email=f"  {taken.email.upper()} ")), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"email": "An account with this email already exists."}


def test_a_concurrent_duplicate_maps_to_the_email_field(monkeypatch, sent):
    from apps.accounts import serializers

    monkeypatch.setattr(
        serializers.StaffAccountCreateSerializer, "validate_email", lambda self, v: v.strip().lower()
    )
    admin = _as(Role.ADMIN)
    sent(lambda: admin.post(URL, _body()))
    body = refused(admin.post(URL, _body()), 400, "VALIDATION_FAILED")  # the unique constraint decides
    assert body["errors"] == {"email": "An account with this email already exists."}


@pytest.mark.parametrize(("phone", "stored"), [("+91 98765 43210", "9876543210"), ("", ""), (None, None)])
def test_the_phone_is_optional_and_normalised_by_the_participant_rule(phone, stored, sent):
    body = _body() if phone is None else _body(phone=phone)
    summary = sent(lambda: _as(Role.ADMIN).post(URL, body)).json()["account"]
    assert summary["phone"] == (stored or "")


@pytest.mark.srs("FR-RBAC-1")
def test_every_account_holds_exactly_one_role():
    # Schema: one role column, never null, and a CHECK that admits exactly one of the seven roles.
    role_fields = [
        f
        for f in Account._meta.concrete_fields
        if getattr(f, "choices", None) and set(dict(f.choices)) == set(Role.values)
    ]  # noqa: E501
    assert [f.name for f in role_fields] == ["role"] and not role_fields[0].null
    assert not [f for f in PermissionGrant._meta.concrete_fields if "role" in f.name]  # grants are not roles
    for bad in [None, "SUPERUSER"]:
        with pytest.raises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE accounts_account SET role = %s WHERE id = %s",
                    [bad, account(role=Role.VOLUNTEER).pk],
                )
    # API: creation takes exactly one role, never a list (see the validation cases above).
    refused(_as(Role.ADMIN).post(URL, _body(role=[Role.VOLUNTEER])), 400, "VALIDATION_FAILED")


# --- Listing (D-4, D-5) -------------------------------------------------------------------------------------


@pytest.fixture
def population():
    return {
        "admin": account(role=Role.ADMIN),
        "volunteer": account(role=Role.VOLUNTEER),
        "suspended volunteer": account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED),
        "vendor": account(role=Role.VENDOR),
        "participant": account(sap="70012340000"),
    }


def _ids(response) -> set[int]:
    assert response.status_code == 200, response.content
    return {row["id"] for row in response.json()["results"]}


def test_an_admin_lists_every_account_with_the_summary_allowlist_only(population):
    api = Api()
    api.login(population["admin"].email)
    response = api.get(URL)
    body = response.json()
    assert body["ok"] is True and body["count"] == len(population)
    assert _ids(response) == {a.pk for a in population.values()}
    assert all(set(row) == SUMMARY_KEYS for row in body["results"])
    text = json.dumps(body)
    for secret in [
        "md5$",
        "argon2",
        "pbkdf2",
        "password",
        "token",
        "consent",
        "id_document",
        "security_state_set",
    ]:
        assert secret not in text, secret


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("role=VOLUNTEER", {"volunteer", "suspended volunteer"}),
        ("state=SUSPENDED", {"suspended volunteer"}),
        ("role=VOLUNTEER&state=ACTIVE", {"volunteer"}),
        ("q=70012340000", {"participant"}),
    ],
)
def test_admin_filters_by_role_state_and_search(population, query, expected):
    api = Api()
    api.login(population["admin"].email)
    assert _ids(api.get(f"{URL}?{query}")) == {population[name].pk for name in expected}


def test_search_matches_name_email_and_unique_user_id_case_insensitively(population):
    api = Api()
    api.login(population["admin"].email)
    vendor = population["vendor"]
    assert vendor.pk in _ids(api.get(f"{URL}?q={vendor.email.upper()}"))
    participant = population["participant"]
    assert _ids(api.get(f"{URL}?q={participant.unique_user_id.lower()}")) == {participant.pk}
    assert population["admin"].pk in _ids(api.get(f"{URL}?q=test person"))


@pytest.mark.parametrize("query", ["role=SUPERUSER", "state=ASLEEP"])
def test_an_invalid_filter_is_refused(population, query):
    api = Api()
    api.login(population["admin"].email)
    assert "".join(refused(api.get(f"{URL}?{query}"), 400, "VALIDATION_FAILED")["errors"]) in {
        "role",
        "state",
    }


def test_listing_is_paginated_with_a_stable_count(population):
    api = Api()
    api.login(population["admin"].email)
    first = api.get(f"{URL}?page_size=2").json()
    assert first["count"] == len(population) and len(first["results"]) == 2 and first["next"]


@pytest.mark.parametrize(
    "query", ["", "role=ADMIN", "role=VENDOR", "role=PARTICIPANT", "q=@example.com", "state=SUSPENDED"]
)
def test_an_event_coordinator_lists_volunteers_only_whatever_the_filters(population, query):
    coordinator = Api()
    coordinator.login(account(role=Role.EVENT_COORDINATOR).email)
    volunteers = {population["volunteer"].pk, population["suspended volunteer"].pk}
    ids = _ids(coordinator.get(f"{URL}?{query}"))
    assert ids <= volunteers  # never anything but Volunteers (D-4)
    if query in ("", "q=@example.com"):
        assert ids == volunteers
    if query == "state=SUSPENDED":
        assert ids == {population["suspended volunteer"].pk}
