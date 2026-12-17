"""Addendum 4.13c rows A1 to A4: check-in and check-out times, the server-computed number of days, the city
each person travels from (stored with the purgeable welfare row) and the seeded Male and Female options."""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest

from apps.accommodation import welfare
from apps.accommodation.models import Application, GenderOption, OccupantWelfare, Settings
from apps.accounts.models import Role
from apps.audit.models import AuditLog
from tests.access.helpers import signed_in
from tests.accommodation.world import (
    CHARGE,
    FIRST_NIGHT,
    LAST_NIGHT,
    constraint_of,
    declaration,
    external,
    identity_of,
    make_application,
    new_key,
    open_booking,
    post,
    put,
    sqlstate,
    staff,
    submit_body,
)

pytestmark = pytest.mark.django_db

URL = "/api/accommodation/applications"
CITY = "Zqcityville"
OTHER_CITY = "Qxothertown"


def send(person=None, others=(), **overrides):
    api = signed_in(person or external())
    return api, post(api, URL, submit_body(others, **overrides), key=new_key())


def refused_on(response, field):
    assert response.status_code == 400, response.content
    assert field in response.json()["errors"], response.json()
    assert Application.objects.count() == 0


def with_city(city) -> dict:
    return {"welfare": declaration(travelling_from=city)}


def group_body(other, **overrides) -> dict:
    body = submit_body([identity_of(other)], **overrides)
    body["others"][0].update(with_city(OTHER_CITY))
    return body


# --- A1 ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["arrival_time", "departure_time"])
@pytest.mark.parametrize("value", [None, "", "9:00", "24:00", "12:60", "12:00:00", "noon", 1200])
def test_both_times_are_required_as_hours_and_minutes(field, value):
    open_booking()
    refused_on(send(**{field: value})[1], field)


def test_the_times_are_stored_and_returned():
    open_booking()
    response = send(arrival_time="14:30", departure_time="09:15")[1]
    assert response.status_code == 201, response.content
    body = response.json()["application"]
    assert (body["arrival_time"], body["departure_time"]) == ("14:30", "09:15")
    row = Application.objects.get()
    assert (row.arrival_time.isoformat(), row.departure_time.isoformat()) == ("14:30:00", "09:15:00")


@pytest.mark.parametrize("departure_time", ["10:00", "09:59"])
def test_a_same_day_stay_needs_a_later_time(departure_time):
    open_booking()
    day = FIRST_NIGHT.isoformat()
    refused_on(
        send(arrival_date=day, departure_date=day, arrival_time="10:00", departure_time=departure_time)[1],
        "departure_time",
    )


def test_a_same_day_stay_with_a_later_time_is_accepted_at_the_full_charge():
    open_booking()
    day = FIRST_NIGHT.isoformat()
    response = send(arrival_date=day, departure_date=day, arrival_time="10:00", departure_time="10:01")[1]
    assert response.status_code == 201, response.content
    body = response.json()["application"]
    assert (body["nights"], body["days"], body["total_paise"]) == (0, 1, CHARGE)


def test_departure_before_arrival_is_refused_whatever_the_times():
    open_booking()
    refused_on(
        send(
            arrival_date=(FIRST_NIGHT + timedelta(days=1)).isoformat(),
            departure_date=FIRST_NIGHT.isoformat(),
            arrival_time="01:00",
            departure_time="23:00",
        )[1],
        "departure_date",
    )


def test_the_config_offers_departure_from_the_first_covered_day():
    open_booking()
    api = signed_in(external())
    body = api.client.get("/api/accommodation/config").json()["accommodation"]
    assert body["departure"]["earliest"] == FIRST_NIGHT.isoformat()


def test_the_database_keeps_the_times_and_refuses_a_same_day_stay_without_a_later_time():
    open_booking()
    assert send()[1].status_code == 201
    row = Application.objects.get()
    assert sqlstate(lambda: Application.objects.filter(pk=row.pk).update(arrival_time="00:01")) == "23001"


def test_the_database_refuses_a_same_day_row_without_times():
    open_booking()
    call = lambda: make_application(  # noqa: E731
        external(), departure_date=FIRST_NIGHT, arrival_date=FIRST_NIGHT, nights=0
    )
    assert constraint_of(call) == "accommodation_app_dates"


def test_a_row_without_times_from_before_the_migration_still_reads():
    open_booking()
    person = external()
    row = make_application(person)
    assert row.arrival_time is None
    body = signed_in(person).client.get(f"{URL}/{row.ref}").json()["application"]
    assert (body["arrival_time"], body["departure_time"]) == (None, None)


# --- A2 ------------------------------------------------------------------------------------------------


def test_the_server_counts_the_calendar_days_and_accepts_an_agreeing_value():
    open_booking()
    days = (LAST_NIGHT - FIRST_NIGHT).days + 2
    response = send(days=days)[1]
    assert response.status_code == 201, response.content
    assert response.json()["application"]["days"] == days


@pytest.mark.parametrize("days", [1, 0, -1, "4", 4.0, True, None])
def test_a_client_day_count_that_disagrees_is_refused(days):
    open_booking()
    refused_on(send(days=days)[1], "days")


def test_the_number_of_days_never_changes_the_charge():
    open_booking()
    api = signed_in(external())
    short = submit_body(departure_date=(FIRST_NIGHT + timedelta(days=1)).isoformat(), days=2)
    response = post(api, URL, short, key=new_key())
    assert response.json()["application"]["total_paise"] == CHARGE


# --- A3 ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("city", [None, "", " a ", "x" * 101, "Pu\x00ne", "Pu\nne", 12])
def test_the_city_is_required_and_bounded(city):
    open_booking()
    response = send(applicant=with_city(city))[1]
    refused_on(response, "welfare[0].travelling_from")


def test_a_declaration_without_a_city_is_refused():
    open_booking()
    data = declaration()
    del data["travelling_from"]
    refused_on(send(applicant={"welfare": data})[1], "welfare[0]")


def test_the_city_is_stored_with_the_purgeable_welfare_row_of_each_person():
    open_booking()
    other = external()
    api = signed_in(external())
    body = group_body(other, applicant=with_city(f"  {CITY}  "))
    assert post(api, URL, body, key=new_key()).status_code == 201
    stored = OccupantWelfare.objects.order_by("occupant__position")
    assert [row.travelling_from for row in stored] == [CITY, OTHER_CITY]
    welfare.purge_due(today=LAST_NIGHT + timedelta(days=400))
    assert OccupantWelfare.objects.count() == 0
    assert not AuditLog.objects.filter(metadata__icontains=CITY).exists()


def test_city_and_contact_appear_in_no_list_detail_audit_log_or_export_payload(caplog):
    open_booking()
    person, other = external(), external()
    api = signed_in(person)
    body = group_body(other, applicant=with_city(CITY))
    with caplog.at_level(logging.DEBUG):
        created = post(api, URL, body, key=new_key())
        assert created.status_code == 201
        ref = created.json()["application"]["ref"]
        admin = signed_in(staff())
        payloads = [created.content]
        for url in (URL, f"{URL}/{ref}", "/api/accommodation/me"):
            payloads.append(api.client.get(url).content)
        for url in (
            "/api/admin/accommodation/applications",
            f"/api/admin/accommodation/applications/{ref}",
            "/api/admin/analytics/dashboard/accommodation",
        ):
            response = admin.client.get(url)
            assert response.status_code == 200, url
            payloads.append(response.content)
    everything = b"".join(payloads).decode() + caplog.text
    everything += "".join(str(row.metadata) + str(row.reason) for row in AuditLog.objects.all())
    for secret in (CITY, OTHER_CITY, "Asha Verma", "9123456780"):
        assert secret not in everything


def test_only_an_admin_reads_another_persons_city_and_the_read_is_audited():
    open_booking()
    person, other = external(), external()
    api = signed_in(person)
    body = group_body(other)
    created = post(api, URL, body, key=new_key())
    ref = created.json()["application"]["ref"]
    url = f"/api/admin/accommodation/applications/{ref}/welfare"
    purpose = {"purpose": "ACCOMMODATION_OPERATIONS", "note": ""}
    lookup = {**purpose, "uid": other.unique_user_id}
    outsiders = [
        api,
        signed_in(other),
        *(
            signed_in(staff(role))
            for role in Role
            if role
            not in (
                Role.ADMIN,
                Role.PARTICIPANT,
            )
        ),
    ]
    for outsider in outsiders:
        for target, data in ((url, purpose), ("/api/admin/accommodation/welfare/lookup", lookup)):
            response = post(outsider, target, data)
            assert response.status_code in (403, 404), response.content
            assert OTHER_CITY.encode() not in response.content
    # the applicant's own declaration does not include the other person's city
    assert OTHER_CITY.encode() not in api.client.get(f"{URL}/{ref}/welfare/mine").content
    before = AuditLog.objects.count()
    read = post(signed_in(staff()), url, purpose)
    assert read.status_code == 200
    assert [row["travelling_from"] for row in read.json()["welfare"]] == ["Pune", OTHER_CITY]
    assert AuditLog.objects.count() > before


def test_a_person_corrects_their_city_and_the_audit_keeps_no_value():
    open_booking()
    api = signed_in(external())
    ref = post(api, URL, submit_body(), key=new_key()).json()["application"]["ref"]
    response = put(api, f"{URL}/{ref}/welfare/mine", declaration(travelling_from=CITY))
    assert response.status_code == 200, response.content
    assert response.json()["welfare"]["travelling_from"] == CITY
    assert not AuditLog.objects.filter(metadata__icontains=CITY).exists()


# --- A4 ------------------------------------------------------------------------------------------------


def test_male_and_female_are_present_after_migration_and_intake_stays_closed():
    assert list(GenderOption.objects.order_by("display_order").values_list("code", "label", "active")) == [
        ("MALE", "Male", True),
        ("FEMALE", "Female", True),
    ]
    assert Settings.objects.get(pk=1).intake_mode == "CLOSED"
