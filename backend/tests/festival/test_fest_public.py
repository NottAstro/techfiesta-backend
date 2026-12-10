# ruff: noqa: S101  (test assertions)
"""`GET /api/fest` (SRS 15.3; FR-API-16, FR-API-17, FR-CNT-4, FR-CNT-5; 4.1 S-7, S-9, S-11, S-12; AT-CFG-02,
AT-CFG-03)."""

from __future__ import annotations

import re

import pytest
from django.conf import settings
from django.test import Client

from apps.accounts.models import AccountSession
from apps.festival.models import Campus, PlatformSettings
from apps.festival.views import FestView
from tests.festival.fest_helpers import (
    CAMPUSES,
    FEST,
    admin_client,
    configured,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

KEYS = [
    "name",
    "edition",
    "theme",
    "tagline",
    "former_name",
    "host",
    "city",
    "email",
    "socials",
    "campuses",
    "start",
    "end",
    "provisional",
    "day_count",
    "days",
]


def _fest(client: Client | None = None, **headers):
    return (client or Client()).get(FEST, **headers)


@pytest.mark.srs("AT-CFG-02", "FR-SYS-5", "FR-API-16")
def test_at_cfg_02_four_days_are_published_with_their_numbers_and_dates():
    admin = admin_client()
    configured(
        admin,
        {
            "festival_start_date": "2027-02-18",
            "festival_end_date": "2027-02-21",
            "day_labels": ["A", None, None, "D"],
        },
    )
    fest = _fest().json()["fest"]
    assert fest["day_count"] == 4 and len(fest["days"]) == 4
    assert [d["day"] for d in fest["days"]] == [1, 2, 3, 4]
    assert [d["date"] for d in fest["days"]] == ["2027-02-18", "2027-02-19", "2027-02-20", "2027-02-21"]
    assert [d["label"] for d in fest["days"]] == ["A", None, None, "D"]
    assert (fest["start"], fest["end"], fest["provisional"]) == ("2027-02-18", "2027-02-21", True)
    assert list(fest) == KEYS  # the SRS 15.3 names, snake_case, plus the additive `end` (S-9)


@pytest.mark.srs("AT-CFG-03", "FR-SYS-6", "FR-API-17", "FR-CNT-5")
def test_at_cfg_03_with_the_dates_unset_start_is_null_and_no_placeholder_day_appears():
    """Mutation: publish placeholder days (or a date) when the dates are unset."""
    response = _fest()
    assert response.status_code == 200
    fest = response.json()["fest"]
    assert fest["start"] is None and fest["end"] is None
    assert fest["day_count"] is None and fest["days"] == []
    assert not re.search(r"\d{4}-\d{2}-\d{2}", response.content.decode())  # no date string anywhere
    assert fest["provisional"] is True


@pytest.mark.srs("FR-SYS-6", "FR-API-17")
def test_a_start_date_alone_is_published_with_no_days():
    configured(admin_client(), {"festival_start_date": "2027-02-18"})
    fest = _fest().json()["fest"]
    assert fest["start"] == "2027-02-18" and fest["end"] is None
    assert fest["day_count"] is None and fest["days"] == []


@pytest.mark.srs("FR-CNT-4", "FR-API-16")
def test_the_admin_sets_info_links_and_campuses_and_the_public_endpoint_publishes_them():
    admin = admin_client()
    configured(
        admin,
        {
            "festival_name": "Techfiesta",
            "edition": "26",
            "theme": "Odyssey",
            "tagline": "Build",
            "former_name": "Old",
            "host": "NMIMS",
            "city": "Pune",
            "contact_email": "Hello@Example.test",
            "social_links": [{"label": "Instagram", "url": "https://example.test/tf"}],
            "provisional_timings": False,
        },
    )
    for name, order in (("Test Campus B", 2), ("Test Campus A", 1)):
        assert (
            send(admin, "POST", CAMPUSES, {"name": name, "display_order": order, "reason": "add"}).status_code
            == 201
        )
    fest = _fest().json()["fest"]
    assert (fest["name"], fest["edition"], fest["theme"], fest["tagline"]) == (
        "Techfiesta",
        "26",
        "Odyssey",
        "Build",
    )
    assert (fest["former_name"], fest["host"], fest["city"], fest["email"]) == (
        "Old",
        "NMIMS",
        "Pune",
        "hello@example.test",
    )
    assert fest["socials"] == [{"label": "Instagram", "url": "https://example.test/tf"}]
    assert fest["provisional"] is False
    assert [c["name"] for c in fest["campuses"]] == ["Test Campus A", "Test Campus B"]  # display order


@pytest.mark.srs("FR-CNT-4")
def test_campuses_are_objects_with_an_id_active_only_in_display_order_then_name_then_id():
    """S-11. Mutation: list inactive campuses, or names instead of objects."""
    Campus.objects.create(name="Gamma", display_order=1)
    Campus.objects.create(name="Alpha", display_order=1)
    Campus.objects.create(name="Beta", display_order=0)
    gone = Campus.objects.create(name="Hidden", display_order=0, is_active=False)
    campuses = _fest().json()["fest"]["campuses"]
    assert [c["name"] for c in campuses] == ["Beta", "Alpha", "Gamma"]
    assert all(set(c) == {"id", "name"} and isinstance(c["id"], int) for c in campuses)
    assert gone.pk not in [c["id"] for c in campuses]


@pytest.mark.srs("FR-CNT-4")
def test_signup_still_matches_the_campus_by_name_ignoring_case():
    """S-11 compatibility (SD-54): the id in /api/fest does not change signup."""
    from apps.accounts.serializers import NmimsSignupSerializer

    Campus.objects.create(name="Test Campus A")
    serializer = NmimsSignupSerializer()
    assert serializer.validate_campus("test campus a").name == "Test Campus A"


@pytest.mark.srs("FR-CNT-4")
def test_signup_still_refuses_an_inactive_campus_that_was_deactivated_through_the_admin_api():
    from rest_framework import serializers

    from apps.accounts.serializers import CAMPUS_NOT_LISTED, NmimsSignupSerializer

    admin = admin_client()
    created = send(admin, "POST", CAMPUSES, {"name": "Test Campus Z", "reason": "add"}).json()["campus"]
    assert NmimsSignupSerializer().validate_campus("Test Campus Z").pk == created["id"]
    send(admin, "PATCH", f"{CAMPUSES}/{created['id']}", {"is_active": False, "reason": "closed"})
    with pytest.raises(serializers.ValidationError) as raised:
        NmimsSignupSerializer().validate_campus("Test Campus Z")
    assert str(raised.value.detail[0]) == CAMPUS_NOT_LISTED
    assert created["id"] not in [c["id"] for c in _fest().json()["fest"]["campuses"]]


# --- Anonymous callers: no session, no cookie (SD-24) -------------------------------------------------------


@pytest.mark.srs("FR-API-16", scope="infrastructure")
def test_an_anonymous_call_creates_no_session_and_sets_no_cookie():
    client = Client()
    response = client.get(FEST)
    assert response.status_code == 200
    assert not response.cookies  # no Set-Cookie at all
    assert settings.SESSION_COOKIE_NAME not in client.cookies
    assert not AccountSession.objects.exists()


# --- S-7: a strong ETag from the body -----------------------------------------------------------------------


@pytest.mark.srs("FR-API-16", scope="infrastructure")
def test_a_matching_if_none_match_gets_304_with_the_same_etag_and_no_body():
    first = _fest()
    etag = first["ETag"]
    assert re.fullmatch(r'"[0-9a-f]{32}"', etag) and first["Cache-Control"] == "no-cache"
    for offered in (etag, f"W/{etag}", f'"other", {etag}', "*"):
        again = _fest(HTTP_IF_NONE_MATCH=offered)
        assert again.status_code == 304 and again.content == b"", offered
        assert again["ETag"] == etag and again["Cache-Control"] == "no-cache"
    assert _fest(HTTP_IF_NONE_MATCH='"0123456789abcdef0123456789abcdef"').status_code == 200


@pytest.mark.srs("FR-API-16", scope="infrastructure")
def test_the_etag_changes_after_any_edit_that_changes_the_body():
    """Mutation: derive the tag from the settings version alone (a campus edit would then not change it)."""
    admin = admin_client()
    tags = [_fest()["ETag"]]

    def changed(note: str) -> None:
        # Compared with the previous tag: an edit can legitimately return the body to an earlier state (the
        # deactivation below empties the campus list again), and then the tag repeats, as it must.
        tag = _fest()["ETag"]
        assert tag != tags[-1], note
        tags.append(tag)

    configured(admin, {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-19"})
    changed("dates")
    configured(admin, {"day_labels": ["Opening", None]})
    changed("a day label")
    configured(admin, {"city": "Pune"})
    changed("an info field")
    created = send(admin, "POST", CAMPUSES, {"name": "Test Campus A", "reason": "add"}).json()["campus"]
    changed("a new campus")
    send(admin, "PATCH", f"{CAMPUSES}/{created['id']}", {"name": "Test Campus B", "reason": "rename"})
    changed("a campus rename")
    send(admin, "PATCH", f"{CAMPUSES}/{created['id']}", {"is_active": False, "reason": "close"})
    changed("a campus deactivation")


@pytest.mark.srs("FR-API-16", scope="infrastructure")
def test_the_etag_is_stable_when_nothing_changed():
    assert _fest()["ETag"] == _fest()["ETag"]


# --- S-12, replaced in 4.2a: the public read limit (NFR-SEC-8) ------------------------------------


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_s_12_fest_is_limited_per_address_by_the_public_read_scope():
    """Deliberate change (4.2a plan §12.1, review M-1): 4.1 left this route unthrottled ("Replace in 4.2a").
    Now `public_json` counts every read per address against `public_reads_per_ip` (default 6,000 per minute),
    so 150 reads pass, and an Admin lowering the setting makes the next read over it a 429 with `Retry-After`.

    Mutation caught: dropping the limit check from `public_json` (the fourth read would be a 200)."""
    assert FestView.throttle_classes == []  # DRF throttling is not used: the helper counts, fail-open
    client = Client()
    assert {client.get(FEST).status_code for _ in range(150)} == {200}
    PlatformSettings.objects.filter(pk=1).update(public_reads_per_ip=3)
    answers = [client.get(FEST) for _ in range(5)]
    assert [a.status_code for a in answers] == [429] * 5  # the 150 above already used this window's count
    assert answers[0]["Retry-After"].isdigit() and answers[0].json()["code"] == "RATE_LIMITED"


def test_the_options_description_publishes_no_operational_note():
    """4.1 security review L-2, re-review N-3: DRF's OPTIONS response shows the view docstring to anonymous
    callers, so operational notes (rate limits, slice plans) live in comments, not in the docstring."""
    body = Client().options(FEST).json()
    description = body.get("description", "")
    assert description, body
    for word in ("rate", "limit", "throttl", "4.2a", "S-12", "session"):
        assert word not in description.lower(), description
