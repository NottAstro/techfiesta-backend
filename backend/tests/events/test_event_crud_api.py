# ruff: noqa: S101  (test assertions)
"""Events: create, read, edit, archive and restore through the Admin API (plan §3.2, §6.2, §9; FR-CFG-3, 5, 8;
FR-DATA-1, FR-DATA-21; E-5, E-6, E-15, E-17, E-21; SD-106 (2), (3), (6))."""

from __future__ import annotations

import re
from datetime import datetime

import pytest
from django.db import DatabaseError, connection, transaction

from apps.audit.actions import AuditAction
from apps.events.models import EventConfigVersion, EventGate, RegisterableEvent
from tests.events.helpers import (
    EVENTS,
    admin_client,
    advance,
    audit_rows,
    create_event,
    event_url,
    exhibit,
    make_category,
    moment,
    ready_fields,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

REF = re.compile(r"^EV-[0-9A-HJKMNP-TV-Z]{8}$")


def patch(client, event: dict, **fields):
    return send(client, "PATCH", event_url(event["id"]), {"version": event["version"], **fields})


def patched(client, event: dict, **fields) -> dict:
    response = patch(client, event, **fields)
    assert response.status_code == 200, response.content
    return response.json()["event"]


@pytest.mark.srs("FR-CFG-5")
def test_an_admin_creates_a_draft_event_with_neutral_defaults_and_a_first_configuration_version():
    """Mutation caught: skip `first_version` (the composite FK fails at commit), or skip the gate row."""
    client = admin_client()
    event = create_event(client, title="  Spaced Title  ")
    assert event["title"] == "Spaced Title"
    assert (event["state"], event["participation_mode"], event["fee_type"], event["fee_amount"]) == (
        "DRAFT",
        "SOLO",
        "FREE",
        0,
    )
    assert (event["capacity_limit"], event["places_taken"], event["places_reserved"]) == (None, 0, 0)
    assert (event["places_remaining"], event["base_coin_reward"], event["winner_coin_reward"]) == (None, 0, 0)
    assert (event["config_version"], event["version"], event["exhibit"], event["category"]) == (
        1,
        1,
        None,
        None,
    )
    assert event["eligibility"] == {
        "participant_types": ["NMIMS", "EXTERNAL"],
        "years": None,
        "campus_ids": [],
        "programmes": None,
        "prior_event_ids": [],
    }
    assert (event["options"], event["slots"], event["staff"]) == ([], [], [])
    assert REF.match(event["ref"])
    assert EventGate.objects.filter(event_id=event["id"]).exists()  # E-31
    (snapshot,) = EventConfigVersion.objects.filter(event_id=event["id"])
    assert snapshot.version == 1 and snapshot.snapshot["fee_amount"] == 0


def _iso(value):
    """A timestamp string as an aware datetime (offsets compare as instants); anything else unchanged."""
    if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}T", value):
        return datetime.fromisoformat(value)
    return value


FR_CFG_5_ROWS = [
    {"title": "Renamed"},
    {"organising_club": "The Club"},
    {"description": "# Heading\n\nA paragraph.\n\n- one\n- two"},
    {"slug": "renamed-slug"},
    {"participation_mode": "TEAM", "min_team_size": 2, "max_team_size": 4},
    {"fee_type": "PAID", "fee_amount": 20000},
    {"capacity_limit": 30},
    {"base_coin_reward": 50},
    {"winner_coin_reward": 200},
    {
        "registration_opens_at": "2027-02-01T10:00:00+05:30",
        "registration_closes_at": "2027-02-14T23:59:00+05:30",
    },
    {"roster_lock_at": "2027-02-15T23:59:00+05:30"},
    {"requires_sidequest_linkage": True},
    {"option_required": True},
]


@pytest.mark.srs("FR-CFG-5", "FR-CFG-13")
@pytest.mark.parametrize("fields", FR_CFG_5_ROWS, ids=[next(iter(f)) for f in FR_CFG_5_ROWS])
def test_every_fr_cfg_5_parameter_is_set_through_the_api_read_back_and_audited_with_before_and_after(fields):
    client = admin_client()
    event = create_event(client)
    updated = patched(client, event, **fields)
    for name, value in fields.items():
        assert _iso(updated[name]) == _iso(value), name
    assert updated["version"] == event["version"] + 1
    row = audit_rows(AuditAction.EVENT_CHANGED, event).filter(metadata__operation="update").get()
    changed = {change["field"]: change for change in row.metadata["changes"]}
    assert set(fields) <= set(changed)
    for name in fields:
        assert changed[name]["before"] == event[name] and _iso(changed[name]["after"]) == _iso(fields[name])
    assert row.actor_role == "ADMIN" and row.event_ref == event["ref"]


@pytest.mark.srs("FR-CFG-8")
@pytest.mark.parametrize("name", ["paradox_name", "hook", "illustration_key", "short_title"])
def test_editorial_fields_are_refused_and_never_appear_in_the_representation(name):
    """Mutation caught: add an editorial column or accept an unknown field."""
    client = admin_client()
    errors = refused(send(client, "POST", EVENTS, {"title": "T", "slug": "t-ed", name: "x"}))["errors"]
    assert errors == {name: "This field is not accepted."}
    event = create_event(client)
    assert name not in event
    assert refused(patch(client, event, **{name: "x"}))["errors"] == {name: "This field is not accepted."}


@pytest.mark.parametrize(
    "name", ["ref", "state", "places_taken", "places_reserved", "config_version", "first_published_at"]
)
def test_the_server_owned_fields_are_never_writable(name):
    client = admin_client()
    event = create_event(client)
    assert refused(patch(client, event, **{name: 1}))["errors"] == {name: "This field is not accepted."}


@pytest.mark.srs("FR-DATA-1")
@pytest.mark.parametrize(
    "slug", ["Upper", "has space", "-lead", "trail-", "dou--ble", "under_score", "a" * 81, "", "ünï", 5, None]
)
def test_a_slug_must_match_the_format_and_length(slug):
    client = admin_client()
    errors = refused(send(client, "POST", EVENTS, {"title": "T", "slug": slug}))["errors"]
    assert "slug" in errors


@pytest.mark.srs("FR-DATA-1")
def test_a_slug_is_unique_and_a_duplicate_is_a_field_error():
    client = admin_client()
    create_event(client, slug="taken-slug")
    errors = refused(send(client, "POST", EVENTS, {"title": "Other", "slug": "taken-slug"}))["errors"]
    assert errors == {"slug": "That slug is already in use."}


@pytest.mark.srs("FR-DATA-1", "FR-CFG-5")
def test_the_public_reference_is_immutable_and_equals_the_audit_event_ref():
    """E-5. Mutation caught: write another value into `event_ref`."""
    client = admin_client()
    event = create_event(client)
    assert REF.match(event["ref"])
    assert audit_rows(AuditAction.EVENT_CHANGED, event).filter(metadata__operation="create").count() == 1
    again = patched(client, event, title="Another title")
    assert again["ref"] == event["ref"]
    assert set(
        audit_rows(AuditAction.EVENT_CHANGED)
        .filter(target_id=str(event["id"]))
        .values_list("event_ref", flat=True)
    ) == {event["ref"]}


@pytest.mark.srs("FR-CFG-14", "FR-CFG-15", scope="infrastructure")
def test_a_governing_edit_bumps_config_version_and_writes_a_snapshot_but_a_content_edit_does_not():
    """E-6. Mutation caught: bump `config_version` for every edit, or never write the snapshot."""
    client = admin_client()
    event = create_event(client)
    content = patched(client, event, title="Retitled", description="Text")
    assert (content["config_version"], content["version"]) == (1, 2)
    governing = patched(client, content, fee_type="PAID", fee_amount=15000)
    assert (governing["config_version"], governing["version"]) == (2, 3)
    versions = {v.version: v for v in EventConfigVersion.objects.filter(event_id=event["id"])}
    assert set(versions) == {1, 2}
    assert versions[1].snapshot["fee_amount"] == 0 and versions[2].snapshot["fee_amount"] == 15000
    assert versions[2].snapshot["fee_type"] == "PAID"
    audited = audit_rows(AuditAction.EVENT_CHANGED, event).filter(metadata__operation="update").last()
    assert audited.metadata["config_version"] == {"before": 1, "after": 2}


def test_the_snapshot_holds_json_native_values_with_ids_for_eligibility():
    client = admin_client()
    event = create_event(client, registration_opens_at="2027-02-01T10:00:00+05:30")
    snapshot = EventConfigVersion.objects.get(event_id=event["id"], version=1).snapshot
    assert snapshot["registration_opens_at"] == "2027-02-01T10:00:00+05:30"
    assert snapshot["eligibility"] == event["eligibility"]


@pytest.mark.srs("FR-CFG-5")
def test_capacity_cannot_go_below_the_places_taken_and_reserved_and_the_message_says_how_to_stop_sign_ups():
    """SD-106 (2), E-17. Mutation caught: drop the service check (the CHECK would then answer a 500)."""
    client = admin_client()
    event = patched(client, create_event(client), capacity_limit=40)
    RegisterableEvent.objects.filter(pk=event["id"]).update(places_taken=27, places_reserved=3)
    event = send(client, "GET", event_url(event["id"])).json()["event"]
    assert event["places_remaining"] == 10
    errors = refused(patch(client, event, capacity_limit=29))["errors"]
    assert errors == {
        "capacity_limit": (
            "Capacity cannot go below the 30 places taken or reserved. To stop sign-ups, close registration."
        )
    }
    assert patched(client, event, capacity_limit=30)["capacity_limit"] == 30


def test_the_capacity_check_holds_against_raw_sql():
    client = admin_client()
    event = patched(client, create_event(client), capacity_limit=5)
    with pytest.raises(DatabaseError) as raised, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE events_registerableevent SET places_taken = 6 WHERE id = %s", [event["id"]])
    assert raised.value.__cause__.diag.constraint_name == "events_event_capacity_respected"


@pytest.mark.srs("FR-CFG-5")
@pytest.mark.parametrize("roster_hours", [-48, 0, 48])
def test_the_roster_lock_is_independent_of_the_registration_close(roster_hours):
    """SD-106 (3). Mutation caught: restore an ordering rule between the two timestamps."""
    client = admin_client()
    closes = "2027-02-14T23:59:00+05:30"
    roster = {-48: "2027-02-12T23:59:00+05:30", 0: closes, 48: "2027-02-16T23:59:00+05:30"}[roster_hours]
    event = create_event(
        client,
        participation_mode="TEAM",
        min_team_size=2,
        max_team_size=4,
        registration_opens_at="2027-02-01T10:00:00+05:30",
        registration_closes_at=closes,
        roster_lock_at=roster,
    )
    assert _iso(event["roster_lock_at"]) == _iso(roster)


@pytest.mark.srs("FR-CFG-3")
def test_an_event_may_have_no_exhibit_and_an_exhibit_many_events_and_an_event_can_move():
    client = admin_client()
    parent = exhibit(client)
    first = create_event(client, exhibit_id=parent["id"])
    second = create_event(client, exhibit_id=parent["id"])
    loose = create_event(client)
    assert first["exhibit"]["id"] == second["exhibit"]["id"] == parent["id"] and loose["exhibit"] is None
    moved = patched(client, second, exhibit_id=None)
    assert moved["exhibit"] is None


def test_an_event_cannot_be_moved_into_an_archived_or_unknown_exhibit():
    client = admin_client()
    parent = exhibit(client)
    send(client, "POST", f"/api/admin/exhibits/{parent['id']}/archive", {"version": 1, "reason": "Closed"})
    event = create_event(client)
    assert "exhibit_id" in refused(patch(client, event, exhibit_id=parent["id"]))["errors"]
    assert refused(patch(client, event, exhibit_id=999_999))["errors"] == {"exhibit_id": "No such exhibit."}
    assert (
        "exhibit_id"
        in refused(send(client, "POST", EVENTS, {"title": "T", "slug": "t-ex", "exhibit_id": parent["id"]}))[
            "errors"
        ]
    )


def test_a_new_category_must_be_active_but_one_already_on_the_event_is_kept():
    client = admin_client()
    offered = make_category()
    event = create_event(client, category_id=offered.pk)
    offered.is_active = False
    offered.save()
    assert patched(client, event, title="Still editable")["category"]["is_active"] is False
    retired = make_category(active=False)
    errors = refused(patch(client, event | {"version": 2}, category_id=retired.pk))["errors"]
    assert errors == {"category_id": "This category is not offered any more."}
    assert refused(patch(client, event | {"version": 2}, category_id=999_999))["errors"] == {
        "category_id": "No such category."
    }


@pytest.mark.srs("FR-DATA-21", scope="infrastructure")
def test_archive_and_restore_need_a_reason_and_an_archived_event_refuses_every_edit():
    """E-15, E-21, SD-106 (6). Mutation caught: let `archive` accept a blank reason, or an archived edit."""
    client = admin_client()
    event = create_event(client)
    url = event_url(event["id"], "/archive")
    assert "reason" in refused(send(client, "POST", url, {"version": 1}))["errors"]
    assert "reason" in refused(send(client, "POST", url, {"version": 1, "reason": "   "}))["errors"]
    archived = send(client, "POST", url, {"version": 1, "reason": "Entered by mistake"})
    assert archived.status_code == 200 and archived.json()["event"]["archived_at"] is not None
    assert refused(patch(client, archived.json()["event"], title="Nope"))["errors"] == {
        "event": "This event is archived. Restore it first."
    }
    assert RegisterableEvent.objects.get(pk=event["id"]).archived_by is not None
    row = audit_rows(AuditAction.EVENT_CHANGED, event).filter(metadata__operation="archive").get()
    assert row.reason == "Entered by mistake"
    restore_url = event_url(event["id"], "/restore")
    assert "reason" in refused(send(client, "POST", restore_url, {"version": 2}))["errors"]
    restored = send(client, "POST", restore_url, {"version": 2, "reason": "It was right after all"})
    assert restored.status_code == 200 and restored.json()["event"]["archived_at"] is None
    assert audit_rows(AuditAction.EVENT_CHANGED, event).filter(metadata__operation="restore").count() == 1


@pytest.mark.srs("FR-DATA-21", scope="infrastructure")
def test_only_a_draft_or_published_event_can_be_archived_and_there_is_no_delete_route():
    client = admin_client()
    event = create_event(client, **ready_fields())
    event = advance(client, event, "PUBLISHED")
    assert (
        send(
            client,
            "POST",
            event_url(event["id"], "/archive"),
            {"version": event["version"], "reason": "Withdrawn"},
        ).status_code
        == 200
    )
    other = advance(client, create_event(client, **ready_fields()), "PUBLISHED", "REGISTRATION_OPEN")
    refusal = refused(
        send(client, "POST", event_url(other["id"], "/archive"), {"version": other["version"], "reason": "x"})
    )
    assert "Only a draft or published event" in refusal["errors"]["event"]
    assert send(client, "DELETE", event_url(other["id"])).status_code == 405


@pytest.mark.srs("FR-CFG-13")
def test_routine_edits_of_a_published_event_need_no_reason_but_say_so_when_given():
    """E-21, SD-106 (6): content and governing edits succeed without a reason, in every state."""
    client = admin_client()
    event = advance(client, create_event(client, **ready_fields()), "PUBLISHED", "REGISTRATION_OPEN")
    after = patched(client, event, title="Late retitle", fee_type="PAID", fee_amount=100, capacity_limit=50)
    assert after["fee_amount"] == 100 and after["state"] == "REGISTRATION_OPEN"
    with_reason = patched(client, after, base_coin_reward=5, reason="Coin policy")
    assert audit_rows(AuditAction.EVENT_CHANGED, event).filter(reason="Coin policy").exists()
    assert with_reason["base_coin_reward"] == 5


def test_a_patch_needs_the_version_and_a_stale_one_is_409_and_a_no_op_is_refused():
    client = admin_client()
    event = create_event(client)
    missing = refused(send(client, "PATCH", event_url(event["id"]), {"title": "x"}))
    assert missing["errors"] == {"version": "This field is required."}
    patched(client, event, title="First")
    stale = refused(patch(client, event, title="Second"), status=409)
    assert stale["errors"] == {"version": "The current version is 2."}
    current = send(client, "GET", event_url(event["id"])).json()["event"]
    nothing = refused(patch(client, current, title="First"))
    assert (nothing["message"], nothing["errors"]) == ("The request changes nothing.", {})


def test_an_unknown_event_is_404_for_read_edit_and_every_action():
    client = admin_client()
    assert refused(send(client, "GET", event_url(999_999)), status=404, code="NOT_FOUND")
    assert refused(
        send(client, "PATCH", event_url(999_999), {"version": 1, "title": "x"}), status=404, code="NOT_FOUND"
    )
    bodies = {
        "/transition": {"to": "PUBLISHED", "expected_state": "DRAFT", "reason": "x"},
        "/archive": {"version": 1, "reason": "x"},
        "/restore": {"version": 1, "reason": "x"},
    }
    for suffix, body in bodies.items():
        assert send(client, "POST", event_url(999_999, suffix), body).status_code == 404, suffix


VALIDATION_CASES = [
    ("title", "   ", "title"),
    ("title", 5, "title"),
    ("title", "x" * 201, "title"),
    ("title", "bell" + chr(7), "title"),
    ("organising_club", "x" * 201, "organising_club"),
    ("description", "x" * 10_001, "description"),
    ("description", "bell" + chr(7), "description"),
    ("description", 12, "description"),
    ("participation_mode", "DUO", "participation_mode"),
    ("fee_type", "PAYG", "fee_type"),
    ("fee_amount", 1.5, "fee_amount"),
    ("fee_amount", "100", "fee_amount"),
    ("fee_amount", True, "fee_amount"),
    ("fee_amount", -1, "fee_amount"),
    ("fee_amount", 2_147_483_648, "fee_amount"),
    ("capacity_limit", 0, "capacity_limit"),
    ("capacity_limit", 100_001, "capacity_limit"),
    ("capacity_limit", "30", "capacity_limit"),
    ("base_coin_reward", -1, "base_coin_reward"),
    ("winner_coin_reward", 1.0, "winner_coin_reward"),
    ("registration_opens_at", "2027-02-01T10:00:00", "registration_opens_at"),
    ("registration_opens_at", "2027-02-01", "registration_opens_at"),
    ("registration_opens_at", "not a date", "registration_opens_at"),
    ("roster_lock_at", 5, "roster_lock_at"),
    ("requires_sidequest_linkage", "yes", "requires_sidequest_linkage"),
    ("option_required", 1, "option_required"),
    ("category_id", 999_999, "category_id"),
    ("category_id", True, "category_id"),
    ("exhibit_id", 0, "exhibit_id"),
    ("min_team_size", 3, "min_team_size"),  # SOLO with a size
    ("fee_type", "PAID", "fee_amount"),  # PAID with no amount
    ("fee_amount", 5, "fee_amount"),  # FREE with an amount
    ("participation_mode", "TEAM", "min_team_size"),  # TEAM with no sizes
]


@pytest.mark.parametrize(("field", "value", "path"), VALIDATION_CASES)
def test_section_9_refusals_name_the_payload_path(field, value, path):
    client = admin_client()
    response = send(client, "POST", EVENTS, {"title": "T", "slug": "t-val", field: value})
    assert path in refused(response)["errors"], (field, value)


def test_section_9_accepts_the_boundaries_and_keeps_markdown_line_breaks():
    client = admin_client()
    markdown = "Line one\r\nLine two\n\n\tIndented <b>not html</b>"
    event = create_event(
        client,
        title="t" * 200,
        slug="s" * 80,
        organising_club="c" * 200,
        description=markdown,
        capacity_limit=100_000,
        base_coin_reward=1_000_000_000,  # Deliberate change (4.6b CF-9)
        fee_type="PAID",
        fee_amount=2_147_483_647,
        participation_mode="TEAM",
        min_team_size=1,
        max_team_size=100,
    )
    assert (
        event["description"] == "Line one\nLine two\n\n\tIndented <b>not html</b>"
    )  # stored as source, verbatim
    assert (event["max_team_size"], event["capacity_limit"]) == (100, 100_000)


def test_timestamps_with_any_offset_are_stored_in_utc_and_returned_with_the_festival_offset():
    client = admin_client()
    event = create_event(client, registration_opens_at="2027-02-01T04:30:00+00:00")
    assert event["registration_opens_at"] == "2027-02-01T10:00:00+05:30"
    assert (
        RegisterableEvent.objects.get(pk=event["id"]).registration_opens_at.utcoffset().total_seconds() == 0
    )


def test_the_window_must_open_before_it_closes_and_the_message_names_the_field():
    client = admin_client()
    errors = refused(
        send(
            client,
            "POST",
            EVENTS,
            {
                "title": "T",
                "slug": "t-w",
                "registration_opens_at": moment(5),
                "registration_closes_at": moment(2),
            },
        )
    )["errors"]
    assert errors == {"registration_closes_at": "Must be after registration opens."}


def test_the_list_is_paginated_newest_first_and_filterable():
    client = admin_client()
    parent = exhibit(client)
    category = make_category()
    first = create_event(client, title="Alpha Quiz", exhibit_id=parent["id"], category_id=category.pk)
    second = create_event(client, title="Beta Hunt")
    archived = create_event(client, title="Gamma Old")
    send(client, "POST", event_url(archived["id"], "/archive"), {"version": 1, "reason": "Old"})
    names = lambda response: [e["title"] for e in response.json()["results"]]  # noqa: E731
    listed = client.get(EVENTS)
    assert names(listed) == ["Beta Hunt", "Alpha Quiz"] and listed.json()["count"] == 2
    # requires_sidequest_linkage feeds the portal's grant scope picker (4.3 portal reconciliation).
    assert set(listed.json()["results"][0]) >= {
        "id",
        "ref",
        "slug",
        "state",
        "places_remaining",
        "version",
        "requires_sidequest_linkage",
    }
    assert names(client.get(EVENTS, {"archived": "true"})) == ["Gamma Old"]
    assert len(client.get(EVENTS, {"archived": "all"}).json()["results"]) == 3
    assert names(client.get(EVENTS, {"exhibit": parent["id"]})) == ["Alpha Quiz"]
    assert names(client.get(EVENTS, {"category": category.pk})) == ["Alpha Quiz"]
    assert names(client.get(EVENTS, {"q": "hunt"})) == ["Beta Hunt"]
    assert names(client.get(EVENTS, {"q": first["ref"]})) == ["Alpha Quiz"]
    assert names(client.get(EVENTS, {"state": "DRAFT"})) == ["Beta Hunt", "Alpha Quiz"]
    assert client.get(EVENTS, {"page_size": 1}).json()["next"]
    for params in ({"state": "NOPE"}, {"archived": "maybe"}, {"exhibit": "x"}):
        refused(client.get(EVENTS, params))
    assert second["id"] > first["id"]
