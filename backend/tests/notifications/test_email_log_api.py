# ruff: noqa: S101  (test assertions)
"""`GET /api/admin/email-log` (4.7a plan §6, §7; FR-CNT-14 "auditable"; ET-18, ET-20)."""

from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from apps.accounts.models import Role
from apps.notifications.models import EmailLog
from tests.festival.fest_helpers import admin_client, client_for, make_account, refused, send
from tests.notifications.template_helpers import EMAIL_LOG

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

KOLKATA = ZoneInfo("Asia/Kolkata")
NON_ADMIN_ROLES = [role for role in Role.values if role != Role.ADMIN]
FIELDS = {
    "id", "recipient", "template", "template_version", "trigger", "purpose", "state", "attempts",
    "last_error", "correlation_id", "account_id", "created_at", "sent_at", "next_attempt_at",
}  # fmt: skip


def _row(day: str = "2027-02-10", hour: int = 12, **fields) -> EmailLog:
    values = {
        "recipient": "someone@example.com",
        "template": "signup_otp",
        "trigger": "identity.signup",
        "correlation_id": uuid.uuid4(),
    }
    values.update(fields)
    row = EmailLog.objects.create(**values)
    when = datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=KOLKATA)
    EmailLog.objects.filter(pk=row.pk).update(created_at=when)
    return row


def _ids(response) -> list[int]:
    assert response.status_code == 200, response.content
    return [r["id"] for r in response.json()["results"]]


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_the_log_lists_newest_first_with_exactly_the_allowlisted_fields_and_no_body():
    """Mutation caught: a body or subject column in the payload, a missing field, or a stable-sort break."""
    client = admin_client()
    old = _row("2027-02-01")
    new = _row("2027-02-09")
    tie_a, tie_b = _row("2027-02-05"), _row("2027-02-05")
    body = client.get(EMAIL_LOG).json()
    assert body["ok"] is True and body["count"] == 4
    assert [r["id"] for r in body["results"]] == [new.pk, tie_b.pk, tie_a.pk, old.pk]
    assert set(body["results"][0]) == FIELDS
    assert not {"body", "subject", "content"} & set(body["results"][0])
    assert body["results"][0]["created_at"].endswith("+05:30")
    assert body["results"][0]["sent_at"] is None and body["results"][0]["template_version"] is None


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_the_log_is_paginated():
    client = admin_client()
    rows = [_row(f"2027-02-{day:02d}") for day in range(1, 6)]
    page = client.get(EMAIL_LOG, {"page_size": 2}).json()
    assert (page["count"], len(page["results"])) == (5, 2) and page["next"]
    assert [r["id"] for r in page["results"]] == [rows[4].pk, rows[3].pk]
    last = client.get(EMAIL_LOG, {"page_size": 2, "page": 3}).json()
    assert [r["id"] for r in last["results"]] == [rows[0].pk] and last["next"] is None


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_each_filter_narrows_the_list_and_they_combine():
    """Mutation caught: any filter ignored (the whole log would come back) or matched loosely."""
    client = admin_client()
    person = make_account(Role.PARTICIPANT)
    a = _row(
        template="signup_otp", state="SENT", trigger="identity.signup", recipient="Mixed.Case@Example.com"
    )
    b = _row(template="password_changed", state="FAILED", trigger="identity.password", account=person)
    c = _row(
        template="password_changed", state="SENT", trigger="identity.password", recipient="other@example.com"
    )
    get = lambda **params: _ids(client.get(EMAIL_LOG, params))  # noqa: E731
    assert set(get(template="password_changed")) == {b.pk, c.pk}
    assert get(state="FAILED") == [b.pk]
    assert set(get(state="SENT")) == {a.pk, c.pk}
    assert get(trigger="identity.signup") == [a.pk]
    assert get(recipient="mixed.case@example.com") == [a.pk]  # exact, ignoring case
    assert get(recipient="mixed.case") == []  # not a prefix or substring search
    assert get(account=person.pk) == [b.pk]
    assert get(correlation_id=str(a.correlation_id)) == [a.pk]
    assert get(template="password_changed", state="SENT") == [c.pk]
    assert get(template="no_such_template") == []


@pytest.mark.srs("FR-CNT-14", "FR-API-8", scope="infrastructure")
def test_a_date_only_range_covers_the_kolkata_days_and_a_bound_is_exclusive_at_the_end():
    """C-16. Mutation caught: UTC days instead of Kolkata days, or an inclusive end."""
    client = admin_client()
    late = _row("2027-02-10", 23)  # 23:00 IST is still the 10th (17:30 UTC)
    early = _row("2027-02-11", 0)  # 00:00 IST on the 11th is the 10th in UTC
    morning = _row("2027-02-11", 9)
    get = lambda **params: set(_ids(client.get(EMAIL_LOG, params)))  # noqa: E731
    assert get(**{"from": "2027-02-10", "to": "2027-02-10"}) == {late.pk}
    assert get(**{"from": "2027-02-11", "to": "2027-02-11"}) == {early.pk, morning.pk}
    assert get(**{"from": "2027-02-10", "to": "2027-02-11"}) == {late.pk, early.pk, morning.pk}
    assert get(**{"from": "2027-02-11T00:00:00+05:30"}) == {early.pk, morning.pk}
    assert get(**{"to": "2027-02-11T00:00:00+05:30"}) == {late.pk}  # `to` as an instant is exclusive


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
@pytest.mark.parametrize(
    "params",
    [
        {"state": "DELIVERED"},
        {"account": "abc"},
        {"account": "0"},
        {"correlation_id": "not-a-uuid"},
        {"from": "yesterday"},
        {"from": "2027-02-11", "to": "2027-02-10"},
        {"unknown": "1"},
        {"template": "x" * 65},
        {"recipient": "x" * 255},
    ],
)
def test_a_bad_filter_is_a_400_and_never_a_500(params):
    refused(admin_client().get(EMAIL_LOG, params))


@pytest.mark.srs("FR-CNT-14", "FR-RBAC-3", scope="infrastructure")
@pytest.mark.parametrize("role", NON_ADMIN_ROLES)
def test_every_other_role_is_refused(role):
    """ET-20: `VIEW_FULL_AUDIT`, Admin only. Mutation caught: the log open to a role (it holds addresses)."""
    refused(client_for(make_account(role)).get(EMAIL_LOG), 403, "FORBIDDEN")


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_anonymous_callers_get_401_and_the_route_is_read_only():
    refused(client_for(None).get(EMAIL_LOG), 401, "AUTHENTICATION_REQUIRED")
    admin = admin_client()
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert send(admin, method, EMAIL_LOG, {}).status_code == 405
