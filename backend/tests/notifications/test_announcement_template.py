# ruff: noqa: E501, S101  (test assertions)
"""The `announcement` email template and multiline values (4.7b1 plan AN-11, AN-12; FR-CNT-13, FR-CNT-15)."""

from __future__ import annotations

import dataclasses

import pytest
from django.core import mail

from apps.notifications import rendering, templates
from apps.notifications.models import EmailState
from apps.notifications.templates import REGISTRY, Kind, Placeholder, TemplateSpec
from tests.content.announcement_helpers import make_announcement, make_dispatch
from tests.festival.fest_helpers import admin_client, refused, send
from tests.notifications.template_helpers import deliver, put_template, ready_row, template_url

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

KEY = "announcement"


def test_the_template_is_registered_by_the_content_app_as_a_notice_with_the_amended_subject_rule():
    spec = REGISTRY[KEY]
    assert spec.kind == Kind.NOTICE and spec.current is not None
    assert spec.subject_names == ("name", "title", "severity_label")  # ET-8, amended for this template only
    assert spec.required_names == ("title", "announcement_body")
    assert spec.placeholder("announcement_body").multiline is True
    assert spec.subject == "{{ severity_label }}: {{ title }}"
    # FR-CNT-13: the trigger row now names it.
    assert dict(templates.FR_CNT_13_TRIGGERS)["Announcements marked for email"] == (KEY,)


def test_a_placeholder_cannot_be_both_multiline_and_in_a_subject():
    bad = TemplateSpec(
        key="bad_multiline",
        label="Bad",
        trigger="t",
        kind=Kind.NOTICE,
        placeholders=(Placeholder("x", "d", "s", in_subject=True, multiline=True),),
        subject="{{ x }}",
        body="{{ x }}",
    )
    with pytest.raises(ValueError, match="multiline"):
        templates.register(bad)
    assert "bad_multiline" not in REGISTRY


def test_a_multiline_placeholder_in_a_subject_is_refused_by_validation():
    spec = REGISTRY[KEY]
    problems = rendering.validate(spec, "{{ announcement_body }}", spec.body)
    assert "announcement_body" in problems["subject"]
    # Even if a spec were altered to mark it in_subject, validate() refuses a multiline value in a subject.
    patched = dataclasses.replace(
        spec,
        placeholders=tuple(
            dataclasses.replace(p, in_subject=True) if p.name == "announcement_body" else p
            for p in spec.placeholders
        ),
    )
    assert "several lines" in rendering.validate(patched, "{{ announcement_body }}", spec.body)["subject"]


def test_the_subject_carries_the_severity_and_the_title_and_the_body_keeps_its_paragraphs():
    """AN-11, AN-12. Mutation caught: `clean_value` used for the body (N-5): the paragraphs would fold."""
    ann = make_announcement(
        title="Hall B is open", body="First paragraph.\n\nSecond paragraph.\nSame paragraph."
    )
    dispatch = make_dispatch(ann)
    target, row = _row_for(dispatch)
    assert deliver(row.pk) == EmailState.SENT
    (sent,) = mail.outbox
    assert sent.subject == "Important: Hall B is open"
    assert "First paragraph.\n\nSecond paragraph.\nSame paragraph." in sent.body


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a\r\nb", "a\nb"),
        ("a\rb", "ab"),
        ("a\n\n\n\n\nb", "a\n\n\nb"),  # at most two blank lines in a row
        ("\n\n a \n\n", " a "),
        ("a\x00b\x07c", "a b c"),
        ("a\u2028b\u2029c", "a b c"),
        ("tab\there", "tab here"),
        ("zero\u200bwidth", "zero width"),
        ("  keeps  inner   spaces ", "  keeps  inner   spaces "),
    ],
)
def test_clean_multiline_keeps_lf_drops_cr_limits_blank_lines_and_replaces_every_other_control(raw, expected):
    assert rendering.clean_multiline(raw) == expected


def test_a_value_cannot_add_a_header_or_a_new_line_to_the_subject():
    """Mutation caught: a title or severity placed unfolded in the subject. The stored title cannot hold a line
    break (the service refuses it), so this plants one in the snapshot directly."""
    ann = make_announcement(
        title="Hello\nBcc: evil@example.com"
    )  # the database allows it; the service does not
    dispatch = make_dispatch(ann)
    target, row = _row_for(dispatch)
    assert deliver(row.pk) == EmailState.SENT
    (sent,) = mail.outbox
    assert "\n" not in sent.subject and "\r" not in sent.subject
    assert sent.bcc == [] and "Bcc" not in sent.extra_headers
    assert sent.subject.startswith("Important: Hello")


def test_the_admin_can_edit_the_template_and_the_edit_is_validated():
    client = admin_client()
    spec = REGISTRY[KEY]
    ok = put_template(
        client, KEY, "{{ severity_label }} from the festival: {{ title }}", spec.body.rstrip() + " Thank you."
    )
    assert ok.status_code == 200, ok.content
    ann = make_announcement(title="Edited wording")
    target, row = _row_for(make_dispatch(ann))
    assert deliver(row.pk) == EmailState.SENT
    assert mail.outbox[0].subject == "Important from the festival: Edited wording"
    # Refused: the body placeholder missing, a subject placeholder that is not allowed, a malformed one.
    assert (
        "announcement_body" in refused(put_template(client, KEY, spec.subject, "No text"))["errors"]["body"]
    )
    assert (
        "title"
        in refused(put_template(client, KEY, spec.subject, "{{ announcement_body }}"))["errors"]["body"]
    )
    bad_subject = refused(put_template(client, KEY, "{{ greeting }}", spec.body))["errors"]["subject"]
    assert "Not allowed in the subject" in bad_subject
    assert (
        "=?"
        in refused(put_template(client, KEY, "=?utf-8?q?x?= {{ title }}", spec.body))["errors"]["subject"]
    )


def test_the_preview_shows_sample_text_with_its_paragraphs_and_writes_nothing():
    client = admin_client()
    spec = REGISTRY[KEY]
    shown = send(client, "POST", template_url(KEY, "/preview"), {"subject": spec.subject, "body": spec.body})
    assert shown.status_code == 200, shown.content
    preview = shown.json()["preview"]
    assert preview["subject"] == "Important: Venue change for a sample event"
    assert "Sample announcement text.\n\nA second paragraph." in preview["body"]
    assert "{{" not in preview["body"]


def _row_for(dispatch):
    """One participant and a queued announcement email for `dispatch`."""
    from django.db import transaction

    from apps.notifications.service import queue_email
    from tests.notifications.template_helpers import person

    target = person(name="Asha Student")
    with transaction.atomic():
        row = queue_email(
            "announcement", account=target, trigger="test", correlation_id=dispatch.correlation_id
        )
    return target, row


def test_the_ready_row_helper_builds_a_sendable_announcement_email():
    target, row = ready_row(KEY)
    assert deliver(row.pk) == EmailState.SENT
