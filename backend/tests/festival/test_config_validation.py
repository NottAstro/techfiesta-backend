# ruff: noqa: S101  (test assertions)
"""One parametrised table per 4.1 plan 5.6 row: accepted and refused values, and the error key."""

from __future__ import annotations

import pytest
from django.conf import settings

from apps.festival.models import PlatformSettings
from tests.festival.fest_helpers import admin_client, configure, configured, refused

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

LONG = "x" * 300
LINK = {"label": "Instagram", "url": "https://example.test/tf"}
LINK0_URL = "social_links[0].url"
BACKSLASH = chr(92)

REFUSED = [
    # dates: a JSON string YYYY-MM-DD or null; nothing else
    ("festival_start_date", "2027-2-18", "festival_start_date"),
    ("festival_start_date", "18-02-2027", "festival_start_date"),
    ("festival_start_date", "20270218", "festival_start_date"),
    ("festival_start_date", "2027-02-18T00:00:00", "festival_start_date"),
    ("festival_start_date", "2027-02-30", "festival_start_date"),
    ("festival_start_date", 20270218, "festival_start_date"),
    ("festival_start_date", True, "festival_start_date"),
    ("festival_end_date", 1.5, "festival_end_date"),
    # the provisional flag: a JSON boolean only
    ("provisional_timings", "true", "provisional_timings"),
    ("provisional_timings", 1, "provisional_timings"),
    ("provisional_timings", None, "provisional_timings"),
    # info text: null, or trimmed, 1..max, no control characters
    ("festival_name", "", "festival_name"),
    ("festival_name", "   ", "festival_name"),
    ("festival_name", "x" * 101, "festival_name"),
    ("festival_name", 5, "festival_name"),
    ("festival_name", "bad\nname", "festival_name"),
    ("former_name", "x" * 101, "former_name"),
    ("city", "x" * 101, "city"),
    ("edition", "x" * 41, "edition"),
    ("theme", LONG[:201], "theme"),
    ("tagline", LONG[:201], "tagline"),
    ("host", LONG[:201], "host"),
    # contact email
    ("contact_email", "not-an-email", "contact_email"),
    ("contact_email", "", "contact_email"),
    ("contact_email", "a" * 250 + "@example.com", "contact_email"),
    ("contact_email", 7, "contact_email"),
    # social links
    ("social_links", "x", "social_links"),
    ("social_links", [LINK] * 13, "social_links"),
    ("social_links", ["https://example.test"], "social_links[0]"),
    ("social_links", [{"label": "A", "url": "https://example.test", "extra": 1}], "social_links[0]"),
    ("social_links", [{"label": "A"}], "social_links[0]"),
    ("social_links", [{"label": "", "url": "https://example.test"}], "social_links[0].label"),
    ("social_links", [{"label": "x" * 41, "url": "https://example.test"}], "social_links[0].label"),
    ("social_links", [{"label": "A", "url": "http://example.test"}], "social_links[0].url"),
    ("social_links", [{"label": "A", "url": "ftp://example.test"}], "social_links[0].url"),
    ("social_links", [{"label": "A", "url": "https://"}], "social_links[0].url"),
    ("social_links", [{"label": "A", "url": "/relative"}], "social_links[0].url"),
    ("social_links", [{"label": "A", "url": "https://user:pw@example.test/"}], "social_links[0].url"),
    ("social_links", [{"label": "A", "url": "https://exa mple.test"}], "social_links[0].url"),
    ("social_links", [{"label": "A", "url": "https://example.test/" + "a" * 500}], "social_links[0].url"),
    ("social_links", [{"label": "A", "url": 5}], "social_links[0].url"),
    # A duplicate ignores the case of the scheme and host only (4.1 review H L-4).
    ("social_links", [LINK, {"label": "B", "url": "HTTPS://EXAMPLE.TEST/tf"}], "social_links[1].url"),
    # 4.1 security review L-1: RFC 3986 characters only (no backslash, quotes, angle brackets, backtick,
    # apostrophe, non-ASCII), a valid % escape, a port in range, a DNS hostname, and https only.
    (
        "social_links",
        [{"label": "A", "url": "https://evil.example" + BACKSLASH + ".good.example/"}],
        LINK0_URL,
    ),
    ("social_links", [{"label": "A", "url": 'https://example.test/"><svg/onload=alert(1)>'}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://example.test/it's"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://example.test/`x`"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://example.test/{x}|^"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://ex" + chr(0xE4) + "mple.test/"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://example.test/%zz"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://example.test:99999/"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://example.test:0/"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://-bad-.test/"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "https://[::1]/"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "javascript:alert(1)"}], LINK0_URL),
    ("social_links", [{"label": "A", "url": "data:text/html,x"}], LINK0_URL),
    # Format and separator characters in single-line text (4.1 review H L-3; security review, info).
    ("tagline", "Right" + chr(0x202E) + "to left", "tagline"),
    ("tagline", "zero" + chr(0x200B) + "width", "tagline"),
    ("city", "two" + chr(0x2028) + "lines", "city"),
    ("day_labels", [None] * 32, "day_labels"),
]


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
@pytest.mark.parametrize(("field", "value", "key"), REFUSED)
def test_a_refused_value_names_its_field_and_writes_nothing(field, value, key):
    client = admin_client()
    body = refused(configure(client, {field: value}))
    assert key in body["errors"], body
    assert PlatformSettings.objects.get().version == 1


ACCEPTED = [
    ("festival_start_date", "2027-02-18", "2027-02-18"),
    ("festival_start_date", "2028-02-29", "2028-02-29"),
    ("provisional_timings", False, False),
    ("festival_name", "x" * 100, "x" * 100),
    ("festival_name", "  Trimmed  ", "Trimmed"),
    ("edition", "x" * 40, "x" * 40),
    ("theme", "x" * 200, "x" * 200),
    ("tagline", "x" * 200, "x" * 200),
    ("host", "Ünïcode host", "Ünïcode host"),
    ("contact_email", "Info@Example.COM", "info@example.com"),
    ("social_links", [LINK], [LINK]),
    ("social_links", [{"label": "L" * 40, "url": "https://example.test/" + "a" * 470}], None),
    # `@` in the path, an xn-- host with a query and fragment, and paths that differ only in case.
    ("social_links", [{"label": "YouTube", "url": "https://www.youtube.com/@techfiesta"}], None),
    ("social_links", [{"label": "IDN", "url": "https://xn--exmple-cua.test/a?b=1&c=2#top"}], None),
    ("social_links", [LINK, {"label": "B", "url": "https://example.test/TF"}], None),
    # Zero-width joiner and non-joiner stay allowed: emoji sequences and Indic shaping (4.1 review H L-3).
    ("tagline", "Code " + chr(0x1F469) + chr(0x200D) + chr(0x1F4BB), None),
    ("festival_name", chr(0x0915) + chr(0x094D) + chr(0x200D) + chr(0x0937), None),
    ("festival_name", chr(0x0915) + chr(0x094D) + chr(0x200C) + chr(0x0937), None),
]


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
@pytest.mark.parametrize(("field", "value", "stored"), ACCEPTED)
def test_an_accepted_value_is_stored_normalised(field, value, stored):
    client = admin_client()
    config = configured(client, {field: value})["config"]
    assert config[field] == (stored if stored is not None else value)


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_twelve_links_are_accepted_and_null_clears_an_info_field():
    client = admin_client()
    links = [{"label": f"L{i}", "url": f"https://example.test/{i}"} for i in range(12)]
    configured(client, {"social_links": links, "city": "Pune"})
    config = configured(client, {"city": None})["config"]
    assert config["city"] is None and config["social_links"] == links


@pytest.mark.srs("FR-CFG-13", scope="infrastructure")
@pytest.mark.parametrize("reason", ["", "   ", "x" * 2001])
def test_the_reason_is_required_and_at_most_2000_characters(reason):
    client = admin_client()
    body = refused(configure(client, {"city": "Pune"}, reason=reason))
    assert "reason" in body["errors"]


def test_an_unknown_key_is_refused_by_name():
    client = admin_client()
    assert "festival_colour" in refused(configure(client, {"festival_colour": "red"}))["errors"]


def test_a_stale_version_is_a_409_even_for_the_4_1_fields():
    client = admin_client()
    configured(client, {"city": "Pune"})
    stale = client.generic(
        "PATCH",
        "/api/admin/config",
        '{"version": 1, "reason": "x", "city": "Goa"}',
        "application/json",
        HTTP_X_CSRFTOKEN=client.cookies[settings.CSRF_COOKIE_NAME].value,
    )
    body = refused(stale, 409)
    assert body["errors"] == {"version": "The current version is 2."}


def test_an_unassigned_character_gets_its_own_message():
    """4.1 re-review N-5: a character unassigned in this server's Unicode version (e.g. a newer emoji) is
    refused with a message that says so, not as a control character."""
    body = refused(configure(admin_client(), {"tagline": "x" + chr(0x0378)}))
    assert body["errors"]["tagline"] == "Contains a character this server does not recognise yet."
