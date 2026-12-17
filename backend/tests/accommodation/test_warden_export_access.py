"""Who may export, and what the export refuses (4.13b WX-2, WX-15, WX-16, WX-17; ED-35; section 11)."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core import mail
from django.urls import get_resolver
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.access.helpers import signed_in
from tests.accommodation.export_world import URL, confirmed
from tests.accommodation.world import external, open_booking, post, staff
from tests.accounts.auth_api import Api
from tests.notifications.template_helpers import deliver

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
REASON = "Warden, Hostel B, first list"


@pytest.fixture(autouse=True)
def booking():
    open_booking()


def body(**extra):
    return {"scope": "FULL", "reason": REASON, **extra}


@pytest.mark.srs("FR-ACM-9", "ED-35", scope="infrastructure")
def test_only_an_admin_may_export_every_other_caller_is_refused_before_anything_is_read():
    confirmed(external())
    anonymous = Api()
    response = anonymous.client.post(URL, json.dumps(body()), content_type="application/json")
    assert response.status_code in (401, 403) and b"PK" not in response.content[:2]
    for role in (
        Role.COIN_MANAGER,
        Role.SIDEQUEST_MANAGER,
        Role.EVENT_COORDINATOR,
        Role.VOLUNTEER,
        Role.VENDOR,
    ):
        refused = post(signed_in(staff(role)), URL, body())
        assert refused.status_code == 403, role
    assert post(signed_in(external()), URL, body()).status_code == 403
    # refused before the body is parsed: a bad body from a non-Admin is still 403, not 400
    assert post(signed_in(external()), URL, {"scope": "NOPE"}).status_code == 403
    assert not AuditLog.objects.filter(action="accommodation.warden_exported").exists()


def test_the_route_answers_only_post_and_no_warden_role_or_route_exists():
    api = signed_in(staff())
    for method in ("get", "put", "patch", "delete"):
        sent = getattr(api.client, method)(
            URL, **({} if method == "get" else {"HTTP_X_CSRFTOKEN": api.token})
        )
        assert sent.status_code == 405, method
    assert not [r.value for r in Role if "WARDEN" in r.value.upper()]
    names = [k for k in get_resolver("tests.security.probe_urls").reverse_dict if isinstance(k, str)]
    assert not [n for n in names if "warden" in n.lower()]


@pytest.mark.srs("FR-ACM-25", scope="infrastructure")
def test_every_input_rule_is_a_400_never_a_500():
    api = signed_in(staff())
    now = timezone.now()
    cases = [
        ({"scope": "ALL", "reason": REASON}, "scope"),
        ({"scope": True, "reason": REASON}, "scope"),
        ({"scope": None, "reason": REASON}, "scope"),
        ({"reason": REASON}, "scope"),
        ({"scope": "FULL", "reason": REASON, "since": now.isoformat()}, "since"),
        ({"scope": "DELTA", "reason": REASON}, "since"),
        ({"scope": "DELTA", "reason": REASON, "since": "2027-01-01T10:00:00"}, "since"),
        ({"scope": "DELTA", "reason": REASON, "since": "not a date"}, "since"),
        ({"scope": "DELTA", "reason": REASON, "since": 12}, "since"),
        ({"scope": "DELTA", "reason": REASON, "since": (now + timedelta(hours=1)).isoformat()}, "since"),
        ({"scope": "DELTA", "reason": REASON, "since": (now - timedelta(days=400)).isoformat()}, "since"),
        ({"scope": "DELTA", "reason": REASON, "since": "2027-01-01T10:00:00+05:30\u0000"}, "since"),
        ({"scope": "FULL"}, "reason"),
        ({"scope": "FULL", "reason": "abc"}, "reason"),
        ({"scope": "FULL", "reason": "x" * 501}, "reason"),
        ({"scope": "FULL", "reason": "bad\u0000reason"}, "reason"),
        ({"scope": "FULL", "reason": 5}, "reason"),
        ({"scope": "FULL", "reason": REASON, "extra": 1}, "extra"),
    ]
    for payload, field in cases:
        response = post(api, URL, payload)
        assert response.status_code == 400, (payload, response.content)
        assert field in response.json()["errors"], (payload, response.json())
    assert post(api, URL, [1, 2]).status_code == 400
    assert not AuditLog.objects.filter(action="accommodation.warden_exported").exists()


def test_a_delta_with_an_offset_is_accepted():
    confirmed(external())
    since = (timezone.now() - timedelta(minutes=10)).astimezone().isoformat()
    assert post(signed_in(staff()), URL, body(scope="DELTA", since=since)).status_code == 200


@pytest.mark.srs("ED-35", scope="infrastructure")
def test_the_other_active_admin_is_noticed_and_nobody_else_with_no_participant_value():
    exporter, other = staff(), staff()
    suspended = staff()
    Account.objects.filter(pk=suspended.pk).update(state=AccountState.SUSPENDED)
    person = external(full_name="Quokka Planted", mobile="9333333333")
    confirmed(person)
    assert post(signed_in(exporter), URL, body()).status_code == 200
    rows = list(EmailLog.objects.filter(template="accommodation_export_notice"))
    active_others = set(
        Account.objects.filter(role=Role.ADMIN, state=AccountState.ACTIVE)
        .exclude(pk=exporter.pk)
        .values_list("pk", flat=True)
    )
    assert other.pk in active_others and suspended.pk not in active_others
    assert sorted(r.account_id for r in rows) == sorted(active_others) and exporter.pk not in active_others
    mail.outbox.clear()
    from apps.notifications.models import EmailState

    mine = next(r for r in rows if r.account_id == other.pk)
    assert deliver(mine.pk) == EmailState.SENT
    text = mail.outbox[0].subject + mail.outbox[0].body
    assert "full list, 1 people" in text and exporter.full_name in text
    for marker in ("Quokka", "9333333333", person.email, person.unique_user_id, "Test group"):
        assert marker not in text


def test_the_exports_are_limited_per_admin_and_fail_closed(monkeypatch):
    from apps.accommodation import limits
    from apps.accounts.throttles import RateLimitStoreUnavailable

    confirmed(external())
    api, other = signed_in(staff()), signed_in(staff())
    for _ in range(limits.EXPORT_LIMIT):
        assert post(api, URL, body()).status_code == 200
    limited = post(api, URL, body())
    assert limited.status_code == 429 and "Retry-After" in limited, limited.content
    assert AuditLog.objects.filter(action="accommodation.warden_exported").count() == limits.EXPORT_LIMIT
    assert post(other, URL, body()).status_code == 200  # the limit is per Admin

    def down(self, key, timeout):
        raise RateLimitStoreUnavailable

    monkeypatch.setattr(limits.ExportLimiter, "_increment", down)
    refused = post(other, URL, body())
    assert refused.status_code == 503 and refused["Content-Type"].startswith("application/json")
    assert AuditLog.objects.filter(action="accommodation.warden_exported").count() == limits.EXPORT_LIMIT + 1
