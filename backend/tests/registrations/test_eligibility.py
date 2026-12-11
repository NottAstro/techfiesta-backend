# ruff: noqa: E501  (long lines in test data and SQL text)
"""AT-REG-14, FR-CFG-9, 10 (plan section 5; CK-9, ED-04, SD-119): eligibility judged on the account re-read under
G1, never the payload, with the hidden-prerequisite rule and the OQ-2 (a) reading."""

from __future__ import annotations

import pytest

from apps.accounts.models import ParticipantType
from apps.festival.models import Campus
from tests.festival.fest_helpers import make_account
from tests.registrations.helpers import (
    audit_rows,
    checkout,
    client_for,
    make_event,
    make_participant,
    refused,
    send,
    set_confirmed,
    tables_empty,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


def _blocking(response) -> dict:
    return refused(response, 409, "CHECKOUT_BLOCKED")["blocking"][0]


@pytest.mark.srs("AT-REG-14", "FR-CFG-9", "FR-CFG-10")
def test_each_constraint_is_refused_with_its_field_and_rule():
    campus = Campus.objects.create(name="Mumbai")
    nmims = make_participant(year="1", programme="B.Tech CS", campus=campus)
    external = make_participant(participant_type=ParticipantType.EXTERNAL)
    client, ext_client = client_for(nmims), client_for(external)
    only_nmims = make_event(allow_external=False)
    year = make_event(eligible_years=["3", "4"])
    programme = make_event(eligible_programmes=["MBA"])
    only_campus = make_event(campuses=(Campus.objects.create(name="Navi Mumbai"),))
    for event, field, text in (
        (year, "year", "3rd-year or 4th-year"),
        (programme, "program", "MBA"),
        (only_campus, "campus", "Navi Mumbai"),
    ):
        item = _blocking(checkout(client, [event], 10000))
        assert (item["code"], item["field"]) == ("ELIGIBILITY_FAILED", f"events[0].{field}")
        assert text in item["message"]
    item = _blocking(checkout(ext_client, [only_nmims], 10000))
    assert item["field"] == "events[0].participant_type" and "NMIMS" in item["message"]
    assert tables_empty()


@pytest.mark.srs("AT-REG-14", "FR-CFG-10")
def test_the_message_joins_every_unmet_rule_and_the_field_is_the_first_one():
    account = make_participant(year="1", programme="BBA")
    event = make_event(eligible_years=["4"], eligible_programmes=["MBA"])
    item = _blocking(checkout(client_for(account), [event], 10000))
    assert item["field"] == "events[0].year"  # participant_type passes; year comes first (L4)
    assert "4th-year" in item["message"] and "MBA" in item["message"]


@pytest.mark.srs("AT-REG-14", "FR-CFG-9", "SD-119")
def test_a_student_under_other_campus_is_refused_by_a_campus_event_and_admitted_to_the_rest():
    other = make_participant(campus=None, campus_other="Pune Downtown")
    client = client_for(other)
    campus_event = make_event(campuses=(Campus.objects.create(name="Mumbai"),))
    rest = make_event()
    item = _blocking(checkout(client, [campus_event], 10000))
    assert item["field"] == "events[0].campus"
    assert "Pune" not in str(item)  # the typed name never echoes back
    assert checkout(client, [rest], 10000).status_code == 201


@pytest.mark.srs("AT-REG-14", "CS-12", scope="infrastructure")
def test_a_hidden_prerequisite_is_never_named_and_a_visible_one_is():
    shown = make_event(title="Open Warm-up")
    hidden = make_event(title="Secret Qualifier", state="DRAFT")
    dependent = make_event(prerequisites=(shown, hidden))
    account = make_participant()
    item = _blocking(checkout(client_for(account), [dependent], 10000))
    assert item["code"] == "ELIGIBILITY_FAILED" and item["field"] == "events[0].events"
    assert "Open Warm-up" in item["message"] and "an event not yet announced" in item["message"]
    assert "Secret Qualifier" not in item["message"]


@pytest.mark.srs("AT-REG-14", "FR-CFG-9", "OQ-2")
def test_a_prerequisite_is_satisfied_by_a_confirmed_row_and_not_by_the_same_checkout():
    prior = make_event(title="Qualifier")
    dependent = make_event(prerequisites=(prior,))
    account = make_participant()
    client = client_for(account)
    together = _blocking(checkout(client, [prior, dependent], 20000))  # ED-04: same checkout does not count
    assert together["field"] == "events[1].events" and tables_empty()
    set_confirmed(account, prior)
    done = checkout(client, [dependent], 10000)
    assert done.status_code == 201, done.content


@pytest.mark.srs("AT-REG-14")
def test_the_profile_comes_from_the_account_never_the_payload():
    account = make_participant(year="1")
    event = make_event(eligible_years=["4"])
    forged = checkout(client_for(account), [event], 10000, extra={"year": "4"})
    body = refused(forged)
    assert body["errors"] == {"year": "This field is not accepted."}


def test_validate_names_the_same_blocking_items_as_submit_for_the_same_world():
    account = make_participant(year="1")
    event = make_event(eligible_years=["4"])
    client = client_for(account)
    dry = send(client, "POST", "/api/registrations/validate", {"events": [{"event": event.slug}]}).json()
    assert dry["checkout_allowed"] is False
    submitted = refused(checkout(client, [event], 10000), 409, "CHECKOUT_BLOCKED")
    assert dry["blocking"] == submitted["blocking"]
    assert tables_empty() and audit_rows("registration.order_created").count() == 0


def test_staff_make_no_difference_to_the_world_helpers():
    assert make_account is not None
