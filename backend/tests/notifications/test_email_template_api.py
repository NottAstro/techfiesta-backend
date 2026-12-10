# ruff: noqa: S101  (test assertions)
"""The Admin email template routes (4.7a plan §6, §7, §12; FR-CNT-15; ET-1, ET-9, ET-10, ET-11, ET-20).

Requests go through the real middleware with CSRF enforced and a real session
(`tests.security.probe_urls`).
"""

from __future__ import annotations

import pytest
from django.core import mail

from apps.accounts.models import Account, AccountState, Role
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog, EmailTemplateVersion
from apps.notifications.templates import REGISTRY
from tests.festival.fest_helpers import admin_client, client_for, make_account, refused, send
from tests.notifications.template_helpers import (
    TEMPLATES,
    current_version,
    deliver,
    put_template,
    template_url,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

KEY = "password_changed"
NEW_SUBJECT = "Security alert for {{ name }}"
NEW_BODY = "{{ greeting }}\n\nYour password changed at {{ changed_at }}. Not you? Reset it now.\n"
NON_ADMIN_ROLES = [role for role in Role.values if role != Role.ADMIN]


def _get(client, key=KEY):
    return client.get(template_url(key)).json()["template"]


@pytest.mark.srs("FR-CNT-15")
def test_an_admin_edits_a_template_and_the_next_email_uses_it_with_no_code_change():
    """FR-CNT-15 end to end: the real password change endpoint, then the worker. Mutation caught: rendering
    from the code instead of the stored version, or a version that does not apply to the next email."""
    admin = admin_client()
    saved = put_template(admin, KEY, NEW_SUBJECT, NEW_BODY, reason="Clearer wording")
    assert saved.status_code == 200, saved.content
    assert saved.json()["template"]["current"]["version"] == 1

    participant = make_account(Role.PARTICIPANT)
    client = client_for(participant)
    changed = send(
        client,
        "POST",
        "/api/auth/password/change",
        {"current": "correct horse battery staple", "next": "a brand new password"},
    )
    assert changed.status_code == 200, changed.content
    row = EmailLog.objects.get(template=KEY, account=participant)
    assert deliver(row.pk) == "SENT"
    (sent,) = mail.outbox
    assert sent.subject == "Security alert for Fest Tester"
    assert sent.body.startswith("Hello Fest Tester,\n\nYour password changed at ")
    assert (
        sent.body.endswith(". Not you? Reset it now.\n") is False
    )  # stored text is trimmed: no final newline
    assert sent.body.endswith(". Not you? Reset it now.")
    row.refresh_from_db()
    assert row.template_version == 1


@pytest.mark.srs("FR-CNT-15")
def test_reset_gives_the_built_in_text_back_and_the_history_keeps_every_version():
    admin = admin_client()
    built_in = _get(admin)["built_in"]
    put_template(admin, KEY, NEW_SUBJECT, NEW_BODY)
    put_template(admin, KEY, "Second {{ name }}", "{{ changed_at }} second")
    reset = send(admin, "POST", template_url(KEY, "/reset"), {"version": 2, "reason": "Back to the original"})
    assert reset.status_code == 200, reset.content
    current = reset.json()["template"]["current"]
    assert (current["version"], current["source"]) == (3, "RESET")
    assert (current["subject"], current["body"]) == (built_in["subject"], built_in["body"])
    assert current["valid"] is True and current["reason"] == "Back to the original"

    versions = admin.get(template_url(KEY, "/versions")).json()
    assert versions["ok"] is True and versions["count"] == 3
    assert [v["version"] for v in versions["results"]] == [3, 2, 1]  # newest first
    newest, middle, oldest = versions["results"]
    assert (newest["uses_default"], newest["subject"], newest["body"]) == (True, None, None)
    assert (middle["subject"], oldest["subject"]) == ("Second {{ name }}", NEW_SUBJECT)
    assert set(oldest) == {"version", "uses_default", "subject", "body", "reason", "changed_by", "created_at"}
    assert oldest["changed_by"]["full_name"] == "Fest Tester" and oldest["reason"] == "Wording"
    assert EmailTemplateVersion.objects.count() == 3  # nothing was overwritten or deleted


@pytest.mark.srs("FR-CNT-15")
def test_the_detail_describes_the_template_for_the_editor():
    admin = admin_client()
    detail = _get(admin, "staff_setup_link")
    assert set(detail) == {"key", "label", "trigger", "kind", "placeholders", "rules", "built_in", "current"}
    assert (detail["key"], detail["kind"]) == ("staff_setup_link", "CREDENTIAL")
    placeholders = {p["name"]: p for p in detail["placeholders"]}
    assert set(placeholders[next(iter(placeholders))]) == {"name", "description", "required", "in_subject"}
    assert (
        placeholders["setup_link"]["required"] is True and placeholders["setup_link"]["in_subject"] is False
    )
    assert placeholders["name"]["in_subject"] is True
    assert detail["rules"] and detail["built_in"] == {
        "subject": REGISTRY["staff_setup_link"].subject,
        "body": REGISTRY["staff_setup_link"].body,
    }
    current = detail["current"]
    assert (current["version"], current["source"], current["valid"], current["problems"]) == (
        0,
        "BUILT_IN",
        True,
        {},
    )
    assert (current["changed_at"], current["changed_by"], current["reason"]) == (None, None, "")
    assert _get(admin)["kind"] == "SECURITY"  # M-1 (c): the takeover alarm has its own kind


@pytest.mark.srs("FR-CNT-15")
def test_the_list_has_every_template_in_registry_order_and_is_paginated():
    admin = admin_client()
    put_template(admin, KEY, NEW_SUBJECT, NEW_BODY)
    listed = admin.get(TEMPLATES).json()
    assert listed["ok"] is True and listed["count"] == len(REGISTRY)
    assert [row["key"] for row in listed["results"]] == list(REGISTRY)
    row = {r["key"]: r for r in listed["results"]}[KEY]
    assert set(row) == {
        "key",
        "label",
        "trigger",
        "kind",
        "version",
        "source",
        "valid",
        "changed_at",
        "changed_by",
    }
    assert (row["version"], row["source"], row["valid"]) == (1, "ADMIN", True)
    assert row["changed_by"]["full_name"] == "Fest Tester"
    untouched = {r["key"]: r for r in listed["results"]}["signup_otp"]
    assert (untouched["version"], untouched["source"], untouched["changed_by"]) == (0, "BUILT_IN", None)
    page = admin.get(TEMPLATES, {"page_size": 2, "page": 2}).json()
    assert [r["key"] for r in page["results"]] == list(REGISTRY)[2:4]


@pytest.mark.srs("FR-CNT-15")
def test_a_stale_version_is_a_409_naming_the_current_version_and_writes_nothing():
    """ET-10, SD-46. Mutation caught: saving over a newer version (a lost update)."""
    admin = admin_client()
    put_template(admin, KEY, NEW_SUBJECT, NEW_BODY)
    stale = refused(put_template(admin, KEY, "Other {{ name }}", "{{ changed_at }} other", version=0), 409)
    assert stale["errors"] == {"version": "The current version is 1."}
    assert EmailTemplateVersion.objects.count() == 1
    stale_reset = refused(
        send(admin, "POST", template_url(KEY, "/reset"), {"version": 0, "reason": "Back"}), 409
    )
    assert stale_reset["errors"] == {"version": "The current version is 1."}
    ahead = refused(put_template(admin, KEY, "Other {{ name }}", "{{ changed_at }} other", version=7), 409)
    assert ahead["errors"]["version"] == "The current version is 1."


@pytest.mark.srs("FR-CNT-15")
def test_saving_the_same_text_or_resetting_a_built_in_template_changes_nothing_and_is_a_400():
    """SD-43. Mutation caught: a version row and an audit record for a change of nothing."""
    admin = admin_client()
    put_template(admin, KEY, NEW_SUBJECT, NEW_BODY)
    same = refused(put_template(admin, KEY, NEW_SUBJECT, NEW_BODY))
    assert same["message"] == "The request changes nothing." and same["errors"] == {}
    untouched = refused(
        send(admin, "POST", template_url("signup_otp", "/reset"), {"version": 0, "reason": "Why"})
    )
    assert untouched["message"] == "The request changes nothing."
    assert EmailTemplateVersion.objects.count() == 1


@pytest.mark.srs("FR-CNT-15")
def test_saving_the_built_in_text_pins_it_as_an_admin_version_and_a_reset_of_a_reset_changes_nothing():
    admin = admin_client()
    built_in = _get(admin, "signup_otp")["built_in"]
    saved = put_template(admin, "signup_otp", built_in["subject"], built_in["body"], reason="Pin the wording")
    assert saved.status_code == 200, saved.content
    assert saved.json()["template"]["current"]["source"] == "ADMIN"
    assert (
        send(
            admin, "POST", template_url("signup_otp", "/reset"), {"version": 1, "reason": "Unpin"}
        ).status_code
        == 200
    )
    refused(send(admin, "POST", template_url("signup_otp", "/reset"), {"version": 2, "reason": "Again"}))


@pytest.mark.srs("FR-CNT-15")
@pytest.mark.parametrize("reason", [None, "", "   ", 5, "x" * 2001, "bad" + chr(0) + "reason"])
def test_a_reason_is_required_and_bounded(reason):
    """FR-AUD-2, SD-93. Mutation caught: a missing, blank or oversized reason accepted (the DB CHECK and
    audit record would then fail with a 500)."""
    admin = admin_client()
    body = {"version": 0, "subject": NEW_SUBJECT, "body": NEW_BODY}
    if reason is not None:
        body["reason"] = reason
    for method, url, payload in (
        ("PUT", template_url(KEY), body),
        (
            "POST",
            template_url(KEY, "/reset"),
            {"version": 0, **({"reason": reason} if reason is not None else {})},
        ),
    ):
        result = refused(send(admin, method, url, payload))
        assert "reason" in result["errors"]
    assert (
        EmailTemplateVersion.objects.count() == 0
        and not AuditLog.objects.filter(action__startswith="config.email").exists()
    )


@pytest.mark.srs("FR-CNT-15")
@pytest.mark.parametrize("version", [True, False, 1.0, 0.5, "0", None, -1, [0], {"v": 0}, 2**31])
def test_the_version_must_be_a_json_integer_of_zero_or_more(version):
    """L-3. Mutation caught: a coercing integer field (true read as 1, "0" as 0, 1.0 as 1)."""
    admin = admin_client()
    for url, payload in (
        (template_url(KEY), {"version": version, "subject": NEW_SUBJECT, "body": NEW_BODY, "reason": "Why"}),
        (template_url(KEY, "/reset"), {"version": version, "reason": "Why"}),
    ):
        result = refused(send(admin, "PUT" if "reset" not in url else "POST", url, payload))
        assert "version" in result["errors"]
    missing = refused(
        send(admin, "PUT", template_url(KEY), {"subject": NEW_SUBJECT, "body": NEW_BODY, "reason": "Why"})
    )
    assert "version" in missing["errors"]


@pytest.mark.srs("FR-CNT-15")
def test_unknown_fields_are_refused_and_the_text_rules_apply_through_the_route():
    admin = admin_client()
    extra = refused(
        send(
            admin,
            "PUT",
            template_url(KEY),
            {"version": 0, "subject": "S", "body": "{{ changed_at }}", "reason": "R", "kind": "NOTICE"},
        )
    )
    assert extra["errors"] == {"kind": "This field is not accepted."}
    reset_extra = refused(
        send(admin, "POST", template_url(KEY, "/reset"), {"version": 0, "reason": "R", "subject": "x"})
    )
    assert reset_extra["errors"] == {"subject": "This field is not accepted."}
    missing = refused(put_template(admin, "signup_otp", "Hi", "no code"))
    assert missing["errors"] == {"body": "Must contain {{ code }}."}
    not_text = refused(
        send(admin, "PUT", template_url(KEY), {"version": 0, "subject": 5, "body": ["x"], "reason": "R"})
    )
    assert not_text["errors"] == {"subject": "Must be text.", "body": "Must be text."}
    assert EmailTemplateVersion.objects.count() == 0


@pytest.mark.srs("FR-CNT-15")
def test_an_unregistered_key_is_404_on_every_route():
    admin = admin_client()
    for method, suffix, payload in (
        ("GET", "", None),
        ("PUT", "", {"version": 0, "subject": "S", "body": "B", "reason": "R"}),
        ("POST", "/reset", {"version": 0, "reason": "R"}),
        ("POST", "/preview", {"subject": "S", "body": "B"}),
        ("GET", "/versions", None),
    ):
        refused(send(admin, method, template_url("no_such_template", suffix), payload), 404, "NOT_FOUND")
    refused(send(admin, "GET", template_url("Signup_OTP")), 404, "NOT_FOUND")


@pytest.mark.srs("FR-CNT-15", "FR-RBAC-3", scope="infrastructure")
@pytest.mark.parametrize("role", NON_ADMIN_ROLES)
def test_every_other_role_is_refused_on_every_template_route(role):
    """ET-20, §2.4: Admin only. Mutation caught: a route open to a role (the write routes first)."""
    client = client_for(make_account(role))
    routes = [
        ("GET", TEMPLATES, None),
        ("GET", template_url(KEY), None),
        ("PUT", template_url(KEY), {"version": 0, "subject": NEW_SUBJECT, "body": NEW_BODY, "reason": "R"}),
        ("POST", template_url(KEY, "/reset"), {"version": 0, "reason": "R"}),
        ("POST", template_url(KEY, "/preview"), {"subject": "S", "body": "{{ changed_at }}"}),
        ("GET", template_url(KEY, "/versions"), None),
    ]
    for method, url, payload in routes:
        refused(send(client, method, url, payload), 403, "FORBIDDEN")
    assert EmailTemplateVersion.objects.count() == 0


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_anonymous_callers_get_401_on_every_template_route():
    client = client_for(None)
    for method, url in (
        ("GET", TEMPLATES),
        ("GET", template_url(KEY)),
        ("PUT", template_url(KEY)),
        ("POST", template_url(KEY, "/reset")),
        ("POST", template_url(KEY, "/preview")),
        ("GET", template_url(KEY, "/versions")),
    ):
        refused(send(client, method, url, {}), 401, "AUTHENTICATION_REQUIRED")


@pytest.mark.srs("FR-CNT-15", "NFR-SEC-7", scope="infrastructure")
def test_a_write_without_a_csrf_token_is_refused():
    admin = admin_client()
    assert admin.generic("PUT", template_url(KEY), '{"version": 0}', "application/json").status_code == 403
    assert admin.generic("POST", template_url(KEY, "/reset"), "{}", "application/json").status_code == 403
    assert admin.generic("POST", template_url(KEY, "/preview"), "{}", "application/json").status_code == 403
    assert EmailTemplateVersion.objects.count() == 0


@pytest.mark.srs("FR-CNT-15", "FR-RBAC-16", scope="infrastructure")
def test_a_suspended_or_demoted_admin_with_a_live_session_cannot_save():
    """ET-11, AUD-30, TD-10: the actor is judged as stored now. At this level the account-state gate refuses
    the suspended session before the view runs, so this test does not by itself catch removing the service's
    actor check (implementation review H L-6): `test_the_service_refuses_a_non_admin_actor_even_when_called_
    directly` and race 3 (`tests_committed/test_email_template_races.py`) catch that."""
    admin_account = make_account(Role.ADMIN)
    client = client_for(admin_account)
    Account.objects.filter(pk=admin_account.pk).update(state=AccountState.SUSPENDED)
    result = send(
        client,
        "PUT",
        template_url(KEY),
        {"version": 0, "subject": NEW_SUBJECT, "body": NEW_BODY, "reason": "R"},
    )
    assert result.status_code in (401, 403) and EmailTemplateVersion.objects.count() == 0


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_the_service_refuses_a_non_admin_actor_even_when_called_directly():
    from apps.audit import service as audit
    from apps.core.errors import ApiError
    from apps.notifications import template_versions

    volunteer = make_account(Role.VOLUNTEER)
    with pytest.raises(ApiError) as refusal:
        template_versions.save(
            KEY, expected_version=0, subject=NEW_SUBJECT, body=NEW_BODY, reason="R",
            actor_id=volunteer.pk, correlation_id=audit.new_correlation_id(),
        )  # fmt: skip
    assert refusal.value.status == 403 and EmailTemplateVersion.objects.count() == 0
    assert current_version(admin_client(), KEY) == 0
