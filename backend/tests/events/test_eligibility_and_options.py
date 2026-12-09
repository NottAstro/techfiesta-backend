# ruff: noqa: S101  (test assertions)
"""Eligibility, options and the evaluator (SRS FR-CFG-4, FR-CFG-9, FR-CFG-10, FR-CFG-11, FR-CFG-14; plan §3.4,
§3.6, §5.4, §9; E-3, E-8, E-14; SD-106 (1), (7); TB-06, TB-61)."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.events import eligibility, guards
from apps.events.models import (
    EventConfigVersion,
    EventEligibleCampus,
    EventOption,
    EventPrerequisite,
    EventState,
    RegisterableEvent,
)
from tests.events.helpers import (
    admin_client,
    advance,
    create_event,
    event_url,
    make_account,
    make_campus,
    ready_fields,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def patch(client, event: dict, **fields):
    return send(client, "PATCH", event_url(event["id"]), {"version": event["version"], **fields})


def patched(client, event: dict, **fields) -> dict:
    response = patch(client, event, **fields)
    assert response.status_code == 200, response.content
    return response.json()["event"]


def fetch(client, event: dict) -> dict:
    return send(client, "GET", event_url(event["id"])).json()["event"]


@pytest.fixture(autouse=True)
def _no_registrations_hook():
    yield
    guards.register_registrations_check(None)


# --- FR-CFG-9: every constraint kind can be attached --------------------------------------------------------


@pytest.mark.srs("FR-CFG-9", scope="infrastructure")
def test_each_constraint_kind_is_attached_stored_and_returned_and_versioned():
    client = admin_client()
    campus, required = make_campus(), create_event(client)
    event = create_event(client)
    wanted = {
        "participant_types": ["NMIMS"],
        "years": ["3", "PG"],
        "campus_ids": [campus.pk],
        "programmes": ["MBA Tech", "  b.tech   cs  "],
        "prior_event_ids": [required["id"]],
    }
    body = patched(client, event, eligibility=wanted)
    assert body["eligibility"] == {**wanted, "programmes": ["MBA Tech", "b.tech cs"]}
    assert (body["config_version"], body["version"]) == (2, 2)
    stored = RegisterableEvent.objects.get(pk=event["id"])
    assert (stored.allow_nmims, stored.allow_external) == (True, False)
    assert stored.eligible_years == ["3", "PG"] and stored.eligible_programmes == ["MBA Tech", "b.tech cs"]
    assert EventEligibleCampus.objects.filter(event_id=event["id"], campus=campus).exists()
    assert EventPrerequisite.objects.filter(event_id=event["id"], required_event_id=required["id"]).exists()
    snapshot = EventConfigVersion.objects.get(event_id=event["id"], version=2).snapshot
    assert snapshot["eligibility"] == body["eligibility"]  # eligibility as id lists in the snapshot


def test_the_eligibility_object_replaces_the_whole_set_and_a_missing_key_takes_its_default():
    client = admin_client()
    campus, required = make_campus(), create_event(client)
    event = create_event(client)
    full = {
        "participant_types": ["NMIMS"],
        "campus_ids": [campus.pk],
        "prior_event_ids": [required["id"]],
        "years": ["1"],
    }
    event = patched(client, event, eligibility=full)
    reset = patched(client, event, eligibility={"programmes": ["MBA"]})
    assert reset["eligibility"] == {
        "participant_types": ["NMIMS", "EXTERNAL"],
        "years": None,
        "campus_ids": [],
        "programmes": ["MBA"],
        "prior_event_ids": [],
    }
    assert not EventEligibleCampus.objects.filter(event_id=event["id"]).exists()
    assert not EventPrerequisite.objects.filter(event_id=event["id"]).exists()
    assert patched(client, reset, eligibility={})["eligibility"]["programmes"] is None


@pytest.mark.srs("FR-CFG-9", scope="infrastructure")
def test_a_campus_restriction_admits_nmims_students_only():
    """SD-106 (1). Mutation caught: allow a campus list with externals (an external has no campus, SD-17)."""
    client = admin_client()
    campus = make_campus()
    event = create_event(client)
    errors = refused(patch(client, event, eligibility={"campus_ids": [campus.pk]}))["errors"]
    assert list(errors) == ["eligibility.campus_ids"] and errors["eligibility.campus_ids"].startswith(
        "A campus restriction admits NMIMS students only"
    )
    ok = patched(client, event, eligibility={"campus_ids": [campus.pk], "participant_types": ["NMIMS"]})
    assert ok["eligibility"]["campus_ids"] == [campus.pk]


def test_a_new_campus_must_exist_and_be_active_but_a_retired_one_already_chosen_is_kept():
    client = admin_client()
    campus = make_campus()
    event = create_event(client)
    nmims = {"participant_types": ["NMIMS"]}
    event = patched(client, event, eligibility={**nmims, "campus_ids": [campus.pk]})
    campus.is_active = False
    campus.save()
    kept = patched(client, event, eligibility={**nmims, "campus_ids": [campus.pk]}, title="Retitled")
    assert kept["eligibility"]["campus_ids"] == [campus.pk]
    retired = make_campus(active=False)
    errors = refused(patch(client, kept, eligibility={**nmims, "campus_ids": [retired.pk]}))["errors"]
    assert errors == {"eligibility.campus_ids[0]": "This campus is not offered any more."}
    errors = refused(patch(client, kept, eligibility={**nmims, "campus_ids": [999_999]}))["errors"]
    assert errors == {"eligibility.campus_ids[0]": "No such campus."}


def test_prerequisites_must_exist_be_live_and_not_the_event_itself():
    client = admin_client()
    event, gone = create_event(client), create_event(client)
    send(client, "POST", event_url(gone["id"], "/archive"), {"version": 1, "reason": "Old"})
    for pk, message in (
        (event["id"], "An event cannot require itself."),
        (999_999, "No such event."),
        (gone["id"], "This event is archived."),
    ):
        errors = refused(patch(client, event, eligibility={"prior_event_ids": [pk]}))["errors"]
        assert errors == {"eligibility.prior_event_ids[0]": message}


@pytest.mark.srs("FR-CFG-9", scope="infrastructure")
def test_the_prerequisite_graph_stays_acyclic_directly_and_through_other_events():
    """E-8. Mutation caught: skip the cycle walk (A requires B and B requires A would both save)."""
    client = admin_client()
    a, b, c = create_event(client), create_event(client), create_event(client)
    a = patched(client, a, eligibility={"prior_event_ids": [b["id"]]})  # A requires B
    cycle = {
        "eligibility.prior_event_ids": (
            "A prerequisite cannot depend on this event, directly or through other events."
        )
    }
    assert refused(patch(client, b, eligibility={"prior_event_ids": [a["id"]]}))["errors"] == cycle
    b = patched(client, b, eligibility={"prior_event_ids": [c["id"]]})  # B requires C
    assert (
        refused(patch(client, c, eligibility={"prior_event_ids": [a["id"]]}))["errors"] == cycle
    )  # C -> A -> B -> C
    assert b["eligibility"]["prior_event_ids"] == [c["id"]]


ELIGIBILITY_CASES = [
    ("not an object", "eligibility"),
    ({"participant_types": []}, "eligibility.participant_types"),
    ({"participant_types": ["STAFF"]}, "eligibility.participant_types"),
    ({"participant_types": ["NMIMS", "NMIMS"]}, "eligibility.participant_types"),
    ({"years": []}, "eligibility.years"),
    ({"years": ["9"]}, "eligibility.years"),
    ({"years": ["1", "1"]}, "eligibility.years"),
    ({"years": "3"}, "eligibility.years"),
    ({"campus_ids": "1"}, "eligibility.campus_ids"),
    ({"campus_ids": [True]}, "eligibility.campus_ids[0]"),
    ({"campus_ids": [0]}, "eligibility.campus_ids[0]"),
    ({"campus_ids": list(range(1, 52))}, "eligibility.campus_ids"),
    ({"prior_event_ids": list(range(1, 12))}, "eligibility.prior_event_ids"),
    ({"prior_event_ids": [5, 5]}, "eligibility.prior_event_ids[1]"),
    ({"programmes": []}, "eligibility.programmes"),
    ({"programmes": [None]}, "eligibility.programmes[0]"),
    ({"programmes": ["MBA", "mba"]}, "eligibility.programmes[1]"),
    ({"programmes": ["  ", "MBA"]}, "eligibility.programmes[0]"),
    ({"programmes": ["x" * 121]}, "eligibility.programmes[0]"),
    ({"programmes": [f"P{n}" for n in range(51)]}, "eligibility.programmes"),
    ({"mode": "ANY"}, "eligibility.mode"),
]


@pytest.mark.parametrize(("value", "path"), ELIGIBILITY_CASES)
def test_section_9_eligibility_refusals_name_the_payload_path(value, path):
    client = admin_client()
    event = create_event(client)
    assert path in refused(patch(client, event, eligibility=value))["errors"]


def test_programmes_are_normalised_and_duplicates_ignoring_case_are_refused():
    client = admin_client()
    event = create_event(client)
    body = patched(client, event, eligibility={"programmes": ["  MBA   Tech  ", "B.Tech"]})
    assert body["eligibility"]["programmes"] == ["MBA Tech", "B.Tech"]
    errors = refused(patch(client, body, eligibility={"programmes": ["MBA Tech", "mba   tech"]}))["errors"]
    assert errors == {"eligibility.programmes[1]": "Duplicate programme (ignoring case)."}


# --- FR-CFG-4, TB-61: options -----------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-4", scope="infrastructure")
def test_an_event_with_options_expresses_a_combined_activity_and_each_option_is_independent_content():
    client = admin_client()
    event = create_event(
        client, option_required=True, options=[{"title": "Solo"}, {"title": "Duo", "display_order": 2}]
    )
    titles = [(o["title"], o["display_order"], o["is_active"]) for o in event["options"]]
    assert titles == [("Solo", 0, True), ("Duo", 2, True)] and event["option_required"] is True
    solo, duo = event["options"]
    edited = patched(client, event, options=[{**solo, "title": "Single"}, duo])
    assert [o["title"] for o in edited["options"]] == ["Single", "Duo"] and edited["config_version"] == 1
    assert edited["options"][0]["id"] == solo["id"]  # options are content: no configuration version


def test_option_titles_are_unique_ignoring_case_bounded_and_swappable():
    client = admin_client()
    event = create_event(client, options=[{"title": "Alpha"}, {"title": "Beta"}])
    alpha, beta = event["options"]
    assert refused(patch(client, event, options=[{"title": "Same"}, {"title": "SAME"}]))["errors"] == {
        "options[1].title": "Option titles must be different, ignoring case."
    }
    swapped = patched(client, event, options=[{**alpha, "title": "Beta"}, {**beta, "title": "Alpha"}])
    assert [o["title"] for o in swapped["options"]] == ["Beta", "Alpha"]  # a swap passes through a temp name
    assert (
        "options"
        in refused(patch(client, swapped, options=[{"title": f"O{n}"} for n in range(31)]))["errors"]
    )
    assert "options[0].title" in refused(patch(client, swapped, options=[{"title": ""}]))["errors"]
    assert (
        "options[0].id" in refused(patch(client, swapped, options=[{"id": 999_999, "title": "x"}]))["errors"]
    )
    assert (
        "options[0].is_active"
        in refused(patch(client, swapped, options=[{"title": "x", "is_active": "y"}]))["errors"]
    )
    assert (
        "options[0].colour"
        in refused(patch(client, swapped, options=[{"title": "x", "colour": "red"}]))["errors"]
    )


def test_an_option_is_deleted_only_while_the_event_has_never_been_published_and_deactivated_after():
    client = admin_client()
    event = create_event(client, **ready_fields(options=[{"title": "Keep"}, {"title": "Drop"}]))
    keep, drop = event["options"]
    event = patched(client, event, options=[keep])  # draft: deletion allowed
    assert [o["title"] for o in event["options"]] == ["Keep"] and not EventOption.objects.filter(
        pk=drop["id"]
    ).exists()
    event = patched(client, event, options=[keep, {"title": "Second"}])
    event = advance(client, event, "PUBLISHED")
    removal = refused(patch(client, event, options=[event["options"][0]]))["errors"]
    assert removal == {
        "options": "Options cannot be removed once the event has been published. Deactivate them instead."
    }
    first, second = event["options"]
    after = patched(client, event, options=[{**first, "is_active": False}, second])
    assert [o["is_active"] for o in after["options"]] == [False, True]


# --- E-14: the edit rules by state ------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_structural_fields_freeze_once_registrations_exist_but_governing_and_content_fields_stay_editable():
    """E-14, §5.4. Mutation caught: ignore the `guards.has_registrations` hook."""
    client = admin_client()
    event = advance(
        client,
        create_event(client, **ready_fields(options=[{"title": "Solo"}])),
        "PUBLISHED",
        "REGISTRATION_OPEN",
    )
    guards.register_registrations_check(lambda candidate: True)
    frozen = "Cannot change this after registrations exist."
    for fields, field in (
        ({"fee_type": "PAID", "fee_amount": 100}, "fee_type"),
        ({"participation_mode": "TEAM", "min_team_size": 2, "max_team_size": 4}, "participation_mode"),
        ({"requires_sidequest_linkage": True}, "requires_sidequest_linkage"),
        ({"options": [{**event["options"][0], "is_active": False}]}, "options"),
    ):
        assert refused(patch(client, event, **fields))["errors"].get(field) == frozen, field
    editable = patched(client, event, capacity_limit=80, base_coin_reward=9, title="Still editable")
    assert (editable["capacity_limit"], editable["title"]) == (80, "Still editable")
    guards.register_registrations_check(None)
    assert patched(client, editable, fee_type="PAID", fee_amount=100)["fee_type"] == "PAID"


def test_a_draft_may_change_structural_fields_even_when_the_hook_reports_registrations():
    client = admin_client()
    event = create_event(client)
    guards.register_registrations_check(lambda candidate: True)
    assert patched(client, event, fee_type="PAID", fee_amount=1)["fee_amount"] == 1


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_from_results_pending_structural_fields_are_frozen_and_from_finalisation_everything_is():
    client = admin_client()
    event = create_event(client, **ready_fields())
    RegisterableEvent.objects.filter(pk=event["id"]).update(
        state=EventState.RESULTS_PENDING, first_published_at=timezone.now()
    )
    pending = fetch(client, event)
    structural = refused(patch(client, pending, fee_type="PAID", fee_amount=5))["errors"]
    assert structural == {"fee_type": "Cannot change this once results are pending."}
    assert patched(client, pending, title="Renamed in results")["title"] == "Renamed in results"
    for state in (EventState.ADMIN_FINALIZED, EventState.SETTLED):
        RegisterableEvent.objects.filter(pk=event["id"]).update(state=state)
        frozen = fetch(client, event)
        assert refused(patch(client, frozen, title="Nope"))["errors"] == {
            "event": "This event is finalised and can no longer be changed."
        }


# --- FR-CFG-10, FR-CFG-11: the evaluator ------------------------------------------------------------------


def _student(**fields) -> Account:
    account = make_account(Role.PARTICIPANT)
    if fields:
        Account.objects.filter(pk=account.pk).update(**fields)
        account.refresh_from_db()
    return account


@pytest.fixture
def restricted():
    """An event restricted on every constraint kind, its campus and its prerequisite event."""
    client = admin_client()
    campus, required = make_campus("Main Campus"), create_event(client, title="Qualifier")
    event = create_event(client)
    patched(
        client,
        event,
        eligibility={
            "participant_types": ["NMIMS"],
            "years": ["3"],
            "campus_ids": [campus.pk],
            "programmes": ["MBA Tech"],
            "prior_event_ids": [required["id"]],
        },
    )
    return RegisterableEvent.objects.get(pk=event["id"]), campus, required


def _eligible(campus):
    return _student(year_of_study="3", campus=campus, programme="mba   TECH")


@pytest.mark.srs("FR-CFG-10", scope="infrastructure")
def test_an_eligible_participant_has_no_failure_and_each_unmet_constraint_is_one_named_failure(restricted):
    event, campus, required = restricted
    confirmed = {required.get("id")}
    assert (
        eligibility.evaluate(event, _eligible(campus), confirmed_event_ids=confirmed) == []
    )  # ignoring case, spaces
    wrong_year = eligibility.evaluate(
        event, _student(year_of_study="2", campus=campus, programme="MBA Tech"), confirmed_event_ids=confirmed
    )
    assert [(f.constraint, f.field, f.message) for f in wrong_year] == [
        ("year", "year", "Open to 3rd-year students only.")
    ]
    no_year = eligibility.evaluate(
        event, _student(campus=campus, programme="MBA Tech"), confirmed_event_ids=confirmed
    )
    assert [f.constraint for f in no_year] == ["year"]
    other = make_campus("Other Campus")
    wrong_campus = eligibility.evaluate(
        event, _student(year_of_study="3", campus=other, programme="MBA Tech"), confirmed_event_ids=confirmed
    )
    assert [(f.constraint, f.field) for f in wrong_campus] == [("campus", "campus")]
    assert "Main Campus" in wrong_campus[0].message
    blank = eligibility.evaluate(
        event, _student(year_of_study="3", campus=campus, programme=""), confirmed_event_ids=confirmed
    )
    assert [(f.constraint, f.field) for f in blank] == [("programme", "program")]
    unmet = eligibility.evaluate(event, _eligible(campus), confirmed_event_ids=set())
    assert [(f.constraint, f.field) for f in unmet] == [("prior_registration", "events")]
    assert "Qualifier" in unmet[0].message


@pytest.mark.srs("FR-CFG-10", scope="infrastructure")
def test_several_unmet_constraints_are_all_reported_and_a_non_participant_fails_the_type_rule(restricted):
    event, campus, _ = restricted
    staff = make_account(Role.ADMIN)  # no participant type of NMIMS or EXTERNAL
    constraints = {f.constraint for f in eligibility.evaluate(event, staff, confirmed_event_ids=set())}
    assert constraints == {"participant_type", "year", "campus", "programme", "prior_registration"}
    message = next(
        f.message
        for f in eligibility.evaluate(event, staff, confirmed_event_ids=set())
        if f.constraint == "participant_type"
    )
    assert message == "Open to NMIMS students only."


@pytest.mark.srs("FR-CFG-11", scope="infrastructure")
def test_a_team_reports_each_ineligible_member_at_its_own_index_and_field(restricted):
    event, campus, required = restricted
    good = _eligible(campus)
    bad_year = _student(year_of_study="1", campus=campus, programme="MBA Tech")
    bad_programme = _student(year_of_study="3", campus=campus, programme="Law")
    members = [good, bad_year, bad_programme]
    confirmed = {m.pk: [required.get("id")] for m in members}
    failures = eligibility.evaluate_team(event, members, confirmed_event_ids=confirmed)
    assert [f.field for f in failures] == ["members[1].year", "members[2].program"]
    assert eligibility.evaluate_team(event, [good], confirmed_event_ids=confirmed) == []


def test_an_event_without_restrictions_admits_a_participant_of_either_type():
    client = admin_client()
    event = RegisterableEvent.objects.get(pk=create_event(client)["id"])
    assert eligibility.evaluate(event, _student(), confirmed_event_ids=set()) == []
    assert eligibility.load(event) == eligibility.Eligibility()
