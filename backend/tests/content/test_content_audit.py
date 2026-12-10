# ruff: noqa: S101  (test assertions)
"""Audit of content changes (FR-AUD-1 "Content: sponsor change, speaker change, FAQ change"; plan §11, CS-20,
CS-25; SD-36, SD-88).

Tiers, sponsors and FAQ entries record values before and after; speakers record changed field NAMES only,
because they are natural persons (SD-88). One record per request, in the same transaction, with a correlation
id."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit import service as audit
from apps.audit.actions import REASON_REQUIRED, AuditAction
from apps.audit.models import AuditLog
from apps.audit.serializers import MODULES
from apps.content import services
from apps.content.models import FaqEntry, SponsorTier
from apps.core.errors import ApiError
from tests.content.content_helpers import (
    FAQ,
    SPEAKERS,
    SPONSORS,
    TIERS,
    admin_client,
    audit_rows,
    new_faq,
    new_speaker,
    new_sponsor,
    new_tier,
    patch,
    send,
    upload,
)
from tests.events.helpers import create_event
from tests.festival.fest_helpers import make_account

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

CODES = {
    "SPONSOR_TIER_CHANGED": "content.sponsor_tier_changed",
    "SPONSOR_CHANGED": "content.sponsor_changed",
    "SPEAKER_CHANGED": "content.speaker_changed",
    "FAQ_CHANGED": "content.faq_changed",
}


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_the_four_codes_belong_to_a_content_module_the_audit_filter_knows():
    """FR-AUD-4: the module list is derived from the codes. Mutation caught: a code outside the `content.`
    prefix, or one that requires a reason on every operation (the reason is optional except on delete)."""
    assert {name: AuditAction[name].value for name in CODES} == CODES
    assert "content" in MODULES
    assert not {AuditAction[name] for name in CODES} & REASON_REQUIRED


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_a_tier_records_its_values_before_and_after_with_the_module_target_and_one_correlation_id():
    client = admin_client()
    tier = new_tier(client, name="Gold", description="Top", display_order=2)
    (created,) = audit_rows(AuditAction.SPONSOR_TIER_CHANGED, tier["id"])
    assert (created.module, created.target_type, created.target_id) == (
        "content",
        "sponsor_tier",
        str(tier["id"]),
    )
    assert created.actor_role == Role.ADMIN and created.reason == "" and created.event_ref == ""
    assert created.metadata == {
        "operation": "create",
        "changes": [
            {"field": "name", "before": None, "after": "Gold"},
            {"field": "description", "before": None, "after": "Top"},
            {"field": "display_order", "before": None, "after": 2},
        ],
    }
    patch(client, f"{TIERS}/{tier['id']}", tier, name="Platinum", reason="Renamed after the contract")
    updated = audit_rows(AuditAction.SPONSOR_TIER_CHANGED, tier["id"]).last()
    assert updated.metadata == {
        "operation": "update",
        "changes": [{"field": "name", "before": "Gold", "after": "Platinum"}],
    }
    assert updated.reason == "Renamed after the contract" and updated.correlation_id != created.correlation_id
    send(client, "DELETE", f"{TIERS}/{tier['id']}", {"version": 2, "reason": "Merged"})
    deleted = audit_rows(AuditAction.SPONSOR_TIER_CHANGED, tier["id"]).last()
    assert deleted.metadata["operation"] == "delete" and deleted.reason == "Merged"
    assert {"field": "name", "before": "Platinum", "after": None} in deleted.metadata["changes"]


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_a_noop_a_stale_version_and_a_refused_value_write_no_audit_row():
    client = admin_client()
    tier = new_tier(client, name="Same")
    count = AuditLog.objects.count()
    patch(client, f"{TIERS}/{tier['id']}", tier, name="Same")  # no-op
    patch(client, f"{TIERS}/{tier['id']}", {"version": 9}, name="Other")  # stale
    send(client, "POST", TIERS, {"name": ""})  # refused value
    assert AuditLog.objects.count() == count


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_the_activation_and_publication_are_recorded_in_the_status_columns():
    client = admin_client()
    sponsor = new_sponsor(client)
    on = patch(client, f"{SPONSORS}/{sponsor['id']}", sponsor, is_active=True).json()["sponsor"]
    patch(client, f"{SPONSORS}/{sponsor['id']}", on, name="Renamed")  # not a flag change
    send(client, "DELETE", f"{SPONSORS}/{sponsor['id']}", {"version": 3, "reason": "Gone"})
    states = [
        (r.metadata["operation"], r.previous_status, r.new_status)
        for r in audit_rows(AuditAction.SPONSOR_CHANGED)
    ]
    assert states == [
        ("create", "", "inactive"),
        ("update", "inactive", "active"),
        ("update", "", ""),
        ("delete", "active", "deleted"),
    ]
    entry = new_faq(client)
    patch(client, f"{FAQ}/{entry['id']}", entry, is_published=True)
    faq_states = [(r.previous_status, r.new_status) for r in audit_rows(AuditAction.FAQ_CHANGED)]
    assert faq_states == [("", "draft"), ("draft", "published")]


@pytest.mark.srs("FR-AUD-1", "FR-AUD-3", scope="infrastructure")
def test_a_speaker_record_carries_field_names_only_and_no_submitted_value_reaches_any_column():
    """SD-88, CS-20. A natural person's name, title, organisation, biography and session are never copied into
    the audit log: not into `metadata`, not into `reason`, not into any other column. Every column of every
    row is searched.

    Mutation caught: record `changes` with values for a speaker (the sentinel would be found)."""
    client = admin_client()
    event = create_event(client)
    speaker = new_speaker(
        client,
        name="Zxqv Quuxington",
        title="Chief Zxqv Officer",
        organisation="Zxqv Laboratories",
        biography="Zxqv biography text with [a link](https://zxqv.example/page).",
        session_title="Zxqv keynote",
        event_id=event["id"],
    )
    url = f"{SPEAKERS}/{speaker['id']}"
    edited = patch(
        client, url, speaker, biography="Zxqv revised biography", name="Zxqv Q. Quuxington"
    ).json()["speaker"]
    shown = patch(client, url, edited, is_active=True).json()["speaker"]
    uploaded = upload(client, f"{url}/photo", shown, field="photo", filename="zxqv-portrait.png").json()[
        "speaker"
    ]
    send(client, "DELETE", f"{url}/photo", {"version": uploaded["version"], "reason": "Photo withdrawn"})
    removed = send(client, "GET", url).json()["speaker"]
    send(client, "DELETE", url, {"version": removed["version"], "reason": "Consent withdrawn"})

    rows = list(audit_rows(AuditAction.SPEAKER_CHANGED))
    assert [r.metadata["operation"] for r in rows] == [
        "create",
        "update",
        "update",
        "image_set",
        "image_removed",
        "delete",
    ]
    assert rows[1].metadata["fields"] == ["name", "biography"] and "changes" not in rows[1].metadata
    assert rows[0].metadata["fields"] == [
        "kind",
        "name",
        "title",
        "organisation",
        "biography",
        "event_id",
        "session_title",
        "display_order",
        "is_active",
    ]  # a field left at null (`session_time`) is not a change
    assert rows[3].metadata["fields"] == ["photo"] and set(rows[3].metadata["image"]) == {"before", "after"}
    assert all(r.event_ref == event["ref"] for r in rows)  # the linked event's ref (E-20)
    dump = " ".join(str(value) for row in AuditLog.objects.values() for value in row.values()).lower()
    for sentinel in ("zxqv", "quuxington", "zxqv-portrait"):
        assert sentinel not in dump, sentinel


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_sponsor_and_faq_images_and_texts_are_recorded_as_values():
    """The institutional records keep before and after (the 4.3 description precedent), and a logo as image
    names."""
    client = admin_client()
    sponsor = new_sponsor(client, name="Acme")
    uploaded = upload(client, f"{SPONSORS}/{sponsor['id']}/logo", sponsor).json()["sponsor"]
    image_set = audit_rows(AuditAction.SPONSOR_CHANGED, sponsor["id"]).last()
    assert image_set.metadata["operation"] == "image_set"
    assert image_set.metadata["changes"] == [
        {"field": "logo", "before": None, "after": uploaded["logo"]["name"]}
    ]
    entry = new_faq(client, answer="Old answer.")
    patch(client, f"{FAQ}/{entry['id']}", entry, answer="New answer.", keywords=["one", "two"])
    changes = audit_rows(AuditAction.FAQ_CHANGED, entry["id"]).last().metadata["changes"]
    assert changes == [
        {"field": "answer", "before": "Old answer.", "after": "New answer."},
        {"field": "keywords", "before": [entry["keywords"][0]], "after": ["one", "two"]},
    ]


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_a_reason_is_optional_everywhere_except_on_delete():
    """CS-25 (replaces OQ-2): the service enforces it, so `REASON_REQUIRED` is unchanged.

    Mutation caught: a reason required on create or edit, or not required on delete."""
    admin = make_account(Role.ADMIN)
    meta = {"correlation_id": uuid.uuid4(), "source_address": None}
    tier = services.create(services.TIER, {"name": "T"}, actor=admin, **meta)  # no reason: fine
    services.update(services.TIER, tier.pk, {"name": "T2"}, version=1, actor=admin, **meta)  # no reason: fine
    for blank in ("", "   "):
        with pytest.raises(ApiError) as refused:
            services.delete(services.TIER, tier.pk, version=2, reason=blank, actor=admin, **meta)
        assert refused.value.status == 400 and refused.value.errors == {
            "reason": "A reason is required to delete a sponsor tier."
        }
    assert SponsorTier.objects.count() == 1
    services.delete(services.TIER, tier.pk, version=2, reason="Merged", actor=admin, **meta)
    assert audit_rows(AuditAction.SPONSOR_TIER_CHANGED).last().reason == "Merged"
    assert not SponsorTier.objects.exists()


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_a_failure_after_the_audit_insert_rolls_back_the_change_and_the_record(monkeypatch):
    """CS-20: one transaction. Mutation caught: write the audit row outside the business transaction (the row
    would survive the rollback), or commit the change before the audit."""
    admin = make_account(Role.ADMIN)
    real = audit.record

    def record_then_fail(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("fail after the audit insert")

    monkeypatch.setattr(services.audit, "record", record_then_fail)
    meta = {"correlation_id": uuid.uuid4(), "source_address": None}
    with pytest.raises(RuntimeError):
        services.create(services.FAQ, {"question": "Q?", "answer": "A."}, actor=admin, **meta)
    assert not FaqEntry.objects.exists()
    assert not AuditLog.objects.filter(action=AuditAction.FAQ_CHANGED).exists()


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize(
    "change",
    [{"state": AccountState.SUSPENDED}, {"security_state": SecurityState.MUST_CHANGE_PASSWORD}],
    ids=["suspended", "restricted"],
)
def test_an_admin_who_was_stopped_after_the_request_began_is_refused_and_nothing_is_written(change):
    """CS-18, AUD-30: the actor is re-read under `FOR SHARE` as stored now, not trusted from the request
    start.

    Mutation caught: trust the `Account` instance the request authenticated with."""
    admin = make_account(Role.ADMIN)
    Account.objects.filter(pk=admin.pk).update(**change)  # after the instance was loaded
    meta = {"correlation_id": uuid.uuid4(), "source_address": None}
    with pytest.raises(ApiError) as refused:
        services.create(services.TIER, {"name": "Late"}, actor=admin, **meta)
    assert refused.value.status == 403 and refused.value.code == "FORBIDDEN"
    assert not SponsorTier.objects.exists() and not audit_rows(AuditAction.SPONSOR_TIER_CHANGED).exists()
