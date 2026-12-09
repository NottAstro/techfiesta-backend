# ruff: noqa: S101  (test assertions)
"""Every template edit and reset is audited with the actor, the reason and the text before and after
(4.7a plan §11; ET-12; FR-CFG-13, AT-CFG-07, FR-AUD-1, FR-AUD-2, FR-AUD-3; SD-88; review K-2, SD-111)."""

from __future__ import annotations

import json

import pytest
from django.db import transaction

from apps.accounts.models import Account, Role
from apps.audit import service as audit
from apps.audit.actions import REASON_REQUIRED, AuditAction
from apps.audit.models import AuditLog
from apps.core.logging import SECRET_KEY_PATTERN
from apps.notifications import template_versions
from apps.notifications.models import EmailTemplateVersion
from apps.notifications.templates import REGISTRY
from tests.festival.fest_helpers import admin_client, make_account, refused, send
from tests.notifications.template_helpers import put_template, template_url

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

KEY = "password_changed"
ACTION = AuditAction.EMAIL_TEMPLATE_CHANGED
SUBJECT = "Alert {{ name }}"
BODY = "{{ greeting }} changed {{ changed_at }}"


def _records():
    return list(AuditLog.objects.filter(action=ACTION).order_by("id"))


@pytest.mark.srs("FR-CFG-13", "AT-CFG-07", "FR-AUD-1", scope="infrastructure")
def test_a_first_edit_is_audited_with_the_actor_the_reason_and_the_text_before_and_after():
    """Mutation caught: any field of the record missing, the built-in text not shown as the "before", the
    version pair wrong, or a record for the wrong module."""
    client = admin_client()
    actor = Account.objects.get(role=Role.ADMIN)
    assert put_template(client, KEY, SUBJECT, BODY, reason="Clearer alert").status_code == 200
    (record,) = _records()
    spec = REGISTRY[KEY]
    assert (record.actor_id, record.actor_role, record.module) == (actor.pk, "ADMIN", "config")
    assert (record.target_type, record.target_id) == ("email_template", KEY)
    assert (record.reason, record.previous_status, record.new_status) == ("Clearer alert", "", "v1")
    assert record.participant_id is None and record.source_address == "127.0.0.1"
    assert record.metadata == {
        "template": KEY,
        "operation": "edit",
        "version": {"before": 0, "after": 1},
        "changes": [
            {"field": "source", "before": "BUILT_IN", "after": "ADMIN"},
            {"field": "subject", "before": spec.subject, "after": SUBJECT},
            {"field": "body", "before": spec.body, "after": BODY},
        ],
    }


@pytest.mark.srs("FR-CFG-13", "AT-CFG-07", scope="infrastructure")
def test_a_later_edit_and_a_reset_record_only_what_changed_with_the_effective_text():
    client = admin_client()
    put_template(client, KEY, SUBJECT, BODY)
    put_template(client, KEY, "Alert 2 {{ name }}", BODY, reason="Subject only")
    send(client, "POST", template_url(KEY, "/reset"), {"version": 2, "reason": "Back to the built-in text"})
    _, second, third = _records()
    assert second.metadata["version"] == {"before": 1, "after": 2}
    assert second.metadata["changes"] == [
        {"field": "subject", "before": SUBJECT, "after": "Alert 2 {{ name }}"}
    ]
    assert (second.previous_status, second.new_status) == ("v1", "v2")
    spec = REGISTRY[KEY]
    assert third.metadata["operation"] == "reset" and third.reason == "Back to the built-in text"
    assert third.metadata["changes"] == [
        {"field": "source", "before": "ADMIN", "after": "RESET"},
        {"field": "subject", "before": "Alert 2 {{ name }}", "after": spec.subject},
        {"field": "body", "before": BODY, "after": spec.body},
    ]


@pytest.mark.srs("FR-AUD-2", scope="infrastructure")
def test_the_action_is_catalogued_requires_a_reason_and_carries_no_credential_looking_key():
    assert ACTION.value == "config.email_template_changed" and ACTION in REASON_REQUIRED
    actor = make_account(Role.ADMIN)
    with pytest.raises(audit.AuditError):
        audit.record(ACTION, actor=actor, correlation_id=audit.new_correlation_id(), reason="  ")
    client = admin_client()
    put_template(client, KEY, SUBJECT, BODY)
    (record,) = _records()

    def keys(value):
        if isinstance(value, dict):
            for name, item in value.items():
                yield name
                yield from keys(item)
        elif isinstance(value, list):
            for item in value:
                yield from keys(item)

    assert not [name for name in keys(record.metadata) if SECRET_KEY_PATTERN.search(name)]
    # SD-88: no personal value in the record (the actor is a column; the text holds placeholders only)
    assert record.actor.email not in json.dumps(record.metadata)


@pytest.mark.srs("FR-CFG-13", "AT-CFG-07", scope="infrastructure")
def test_a_failure_after_the_insert_rolls_back_the_version_and_the_audit_record(monkeypatch):
    """Mutation caught: the version row committed outside the audit's transaction (no record of a change)."""
    actor = make_account(Role.ADMIN)

    def broken(*args, **kwargs):
        raise RuntimeError("the audit write failed")

    monkeypatch.setattr(audit, "record", broken)
    with pytest.raises(RuntimeError, match="audit write failed"), transaction.atomic():
        template_versions.save(
            KEY, expected_version=0, subject=SUBJECT, body=BODY, reason="R",
            actor_id=actor.pk, correlation_id=audit.new_correlation_id(),
        )  # fmt: skip
    assert EmailTemplateVersion.objects.count() == 0 and _records() == []


@pytest.mark.srs("FR-CFG-13", scope="infrastructure")
def test_a_save_that_does_not_complete_leaves_neither_a_version_nor_a_record():
    """Stale, no-op, invalid and forbidden requests write nothing."""
    client = admin_client()
    put_template(client, KEY, SUBJECT, BODY)
    refused(put_template(client, KEY, "Other {{ name }}", BODY, version=0), 409)
    refused(put_template(client, KEY, SUBJECT, BODY))  # nothing changes
    refused(put_template(client, KEY, "x", "no placeholder"))  # a required placeholder is missing
    assert EmailTemplateVersion.objects.count() == 1 and len(_records()) == 1


@pytest.mark.srs("FR-AUD-3", "FR-AUD-4", scope="infrastructure")
def test_the_record_is_visible_in_the_audit_log_by_module_and_action():
    client = admin_client()
    put_template(client, KEY, SUBJECT, BODY)
    by_action = client.get("/api/admin/audit", {"action": ACTION.value}).json()
    by_module = client.get("/api/admin/audit", {"module": "config"}).json()
    assert by_action["count"] == 1 and by_action["results"][0]["target"] == {
        "type": "email_template",
        "id": KEY,
    }
    assert any(row["action"] == ACTION.value for row in by_module["results"])
